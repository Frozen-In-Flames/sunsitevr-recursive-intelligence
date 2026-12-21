"""Best-available intelligence APIs, wired into one recursive loop.

Selection rule: an API earns a slot only if it can generate, critique, or
revise inside the loop. No placeholder slots for companies without a
usable intelligence API, and no loyalty to any company list: providers
are chosen on capability, so the strongest APIs are used wherever they
come from.

Meta (Model API) and Microsoft (Azure OpenAI) are the proven prototype
pair. Anthropic (Claude), Google (Gemini), OpenAI, Amazon (Bedrock via
operator gateway), and xAI (Grok) complete the cross-provider bench.
Keys are read from the server environment only and are never returned
to subscribers. Mock mode is deterministic for tests/dev.
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass


@dataclass
class Provider:
    name: str
    company: str
    api: str
    role_hint: str
    configured: bool
    note: str = ""

    def status(self, mock: bool) -> dict:
        return {
            "name": self.name, "company": self.company, "api": self.api,
            "role_hint": self.role_hint,
            "mode": "mock" if mock else ("live" if self.configured else "disabled"),
            "note": self.note,
        }


def registry(env: dict | None = None) -> dict[str, Provider]:
    e = env if env is not None else os.environ
    return {
        "meta": Provider("meta", "Meta", "Meta Model API", "generator/critic",
                         bool(e.get("META_API_KEY") and e.get("META_MODEL")),
                         "Prototype pair with Microsoft Azure, proven manually Dec 2026."),
        "microsoft": Provider("microsoft", "Microsoft", "Azure OpenAI",
                              "generator/critic",
                              bool(e.get("AZURE_OPENAI_ENDPOINT") and e.get("AZURE_OPENAI_KEY")
                                   and e.get("AZURE_OPENAI_DEPLOYMENT")),
                              "Prototype pair with Meta Muse, proven manually Dec 2026."),
        "anthropic": Provider("anthropic", "Anthropic", "Claude API",
                              "critic/generator",
                              bool(e.get("ANTHROPIC_API_KEY") and e.get("ANTHROPIC_MODEL")),
                              "Independent reasoning and critique bench."),
        "google": Provider("google", "Google", "Gemini API", "generator/critic",
                           bool(e.get("GOOGLE_API_KEY"))),
        "openai": Provider("openai", "OpenAI", "OpenAI API", "generator/critic",
                           bool(e.get("OPENAI_API_KEY") and e.get("OPENAI_MODEL"))),
        "amazon": Provider("amazon", "Amazon", "AWS Bedrock (operator gateway)",
                           "generator/critic",
                           bool(e.get("AMAZON_GATEWAY_URL") and e.get("AMAZON_GATEWAY_KEY")),
                           "SigV4 stays inside AWS; the gateway holds AWS credentials."),
        "xai": Provider("xai", "xAI", "Grok API", "generator/critic",
                        bool(e.get("XAI_API_KEY") and e.get("XAI_MODEL"))),
    }


# Every registered provider is generative. There are no decorative slots:
# if it cannot work inside the loop, it is not in the registry.
GENERATIVE = ("meta", "microsoft", "anthropic", "google", "openai",
              "amazon", "xai")


def _post(url: str, payload: dict, headers: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 operator-configured URL
        return json.loads(r.read().decode())


def _chat_completions(base: str, model: str, prompt: str, key: str) -> str:
    """OpenAI-compatible chat completions (Meta, OpenAI, xAI)."""
    out = _post(f"{base.rstrip('/')}/chat/completions",
                {"model": model,
                 "messages": [{"role": "user", "content": prompt}]},
                {"Authorization": f"Bearer {key}"})
    return out["choices"][0]["message"]["content"]


def call_live(name: str, prompt: str, env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    if name == "meta":
        return _chat_completions(
            e.get("META_BASE_URL", "https://api.llama.com/compat/v1"),
            e["META_MODEL"], prompt, e["META_API_KEY"])
    if name == "openai":
        return _chat_completions(
            e.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            e["OPENAI_MODEL"], prompt, e["OPENAI_API_KEY"])
    if name == "xai":
        return _chat_completions(
            e.get("XAI_BASE_URL", "https://api.x.ai/v1"),
            e["XAI_MODEL"], prompt, e["XAI_API_KEY"])
    if name == "anthropic":
        out = _post("https://api.anthropic.com/v1/messages",
                    {"model": e["ANTHROPIC_MODEL"], "max_tokens": 4096,
                     "messages": [{"role": "user", "content": prompt}]},
                    {"x-api-key": e["ANTHROPIC_API_KEY"],
                     "anthropic-version": "2023-06-01"})
        return "".join(block.get("text", "") for block in out["content"]
                       if block.get("type") == "text")
    if name == "microsoft":
        base = e["AZURE_OPENAI_ENDPOINT"].rstrip("/")
        dep = e["AZURE_OPENAI_DEPLOYMENT"]
        out = _post(f"{base}/openai/deployments/{dep}/chat/completions?api-version=2024-10-21",
                    {"messages": [{"role": "user", "content": prompt}]},
                    {"api-key": e["AZURE_OPENAI_KEY"]})
        return out["choices"][0]["message"]["content"]
    if name == "google":
        model = e.get("GOOGLE_MODEL", "gemini-2.5-flash")
        out = _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            {"contents": [{"parts": [{"text": prompt}]}]},
            {"x-goog-api-key": e["GOOGLE_API_KEY"]})
        return out["candidates"][0]["content"]["parts"][0]["text"]
    if name == "amazon":
        out = _post(e["AMAZON_GATEWAY_URL"],
                    {"model": e.get("AMAZON_MODEL", ""), "prompt": prompt},
                    {"Authorization": f"Bearer {e['AMAZON_GATEWAY_KEY']}"})
        return out.get("text") or out["choices"][0]["message"]["content"]
    raise ValueError(f"provider {name!r} is not a generative adapter")


def call_mock(name: str, prompt: str, role: str, round_no: int) -> str:
    """Deterministic stand-in that measurably improves across rounds."""
    if role == "generate":
        return (f"[{name}] Draft answer (round {round_no}). Core response to the task, "
                "with structure and a first pass at evidence.")
    if role == "critique":
        return (f"[{name}] Critique (round {round_no}): tighten claims, add evidence, "
                "cover edge cases, state limits, end with next steps.")
    if role == "revise":
        sections = ["Revised answer", "Evidence", "Edge cases", "Limits", "Next steps"]
        keep = sections[: min(len(sections), 1 + round_no)]
        return f"[{name}] " + " | ".join(keep) + f" (round {round_no} revision)."
    raise ValueError(role)


def call(name: str, prompt: str, role: str, round_no: int,
         mock: bool, env: dict | None = None) -> str:
    if name not in GENERATIVE:
        raise ValueError(f"provider {name!r} cannot generate (not in the registry)")
    if mock:
        return call_mock(name, prompt, role, round_no)
    return call_live(name, prompt, env)
