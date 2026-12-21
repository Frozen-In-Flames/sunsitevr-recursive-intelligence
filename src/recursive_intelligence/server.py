"""Turnkey HTTP service: signed-in users, paid subscription gate, metered runs.

Stdlib only. Run:  PYTHONPATH=src python3 -m recursive_intelligence.server
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import billing, providers
from .core import PLANS, Store, plan_price_cents, run_loop

WEB = Path(__file__).resolve().parents[2] / "web" / "index.html"


def make_handler(store: Store, env: dict):
    mock = env.get("BUNDLE_MOCK", "1") == "1"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep stdout clean
            pass

        def _send(self, code: int, body, ctype="application/json"):
            raw = body if isinstance(body, bytes) else (
                body.encode() if ctype != "application/json" else json.dumps(body).encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _json(self) -> dict:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or b"{}")

        def _user(self):
            auth = self.headers.get("Authorization", "")
            return store.user_for_token(auth[7:] if auth.startswith("Bearer ") else None)

        def do_GET(self):
            if self.path == "/":
                return self._send(200, WEB.read_bytes(), "text/html; charset=utf-8")
            if self.path == "/health":
                return self._send(200, {"ok": True, "mock": mock})
            if self.path == "/v1/providers":
                reg = providers.registry(env)
                return self._send(200, {"providers": [p.status(mock) for p in reg.values()]})
            if self.path == "/v1/plans":
                return self._send(200, {"plans": {
                    k: {"credits": v["credits"], "max_rounds": v["max_rounds"],
                        "price_cents_month": plan_price_cents(k, env)}
                    for k, v in PLANS.items()}})
            if self.path == "/auth/me":
                user = self._user()
                if not user:
                    return self._send(401, {"error": "sign in required"})
                sub = store.subscription(user["id"])
                return self._send(200, {"email": user["email"], "subscription":
                                        dict(sub) if sub else None})
            if self.path == "/v1/runs":
                user = self._user()
                if not user:
                    return self._send(401, {"error": "sign in required"})
                rows = store.db.execute(
                    "SELECT id,task,score,rounds,credits_used,created FROM runs "
                    "WHERE user_id=? ORDER BY id DESC LIMIT 50", (user["id"],)).fetchall()
                return self._send(200, {"runs": [dict(r) for r in rows]})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            try:
                if self.path == "/auth/register":
                    b = self._json()
                    uid = store.register(b["email"], b["password"])
                    return self._send(201, {"user_id": uid})
                if self.path == "/auth/login":
                    b = self._json()
                    return self._send(200, {"token": store.login(b["email"], b["password"])})
                if self.path == "/auth/logout":
                    auth = self.headers.get("Authorization", "")
                    store.logout(auth[7:] if auth.startswith("Bearer ") else "")
                    return self._send(200, {"ok": True})
                if self.path == "/billing/webhook":
                    n = int(self.headers.get("Content-Length", 0))
                    payload = self.rfile.read(n)
                    event = billing.verify_webhook(
                        payload, self.headers.get("Stripe-Signature", ""),
                        env.get("STRIPE_WEBHOOK_SECRET", ""))
                    return self._send(200, {"result": billing.handle_event(store, event)})
                if self.path == "/admin/grant":
                    if not env.get("BUNDLE_ADMIN_TOKEN") or \
                            self.headers.get("X-Admin-Token") != env["BUNDLE_ADMIN_TOKEN"]:
                        return self._send(403, {"error": "admin token required"})
                    b = self._json()
                    store.grant(int(b["user_id"]), b.get("plan", "starter"),
                                int(b.get("days", 30)), source="admin")
                    return self._send(200, {"ok": True})

                user = self._user()
                if not user:
                    return self._send(401, {"error": "sign in required"})
                if self.path == "/billing/checkout":
                    b = self._json()
                    url = billing.create_checkout(user["id"], user["email"],
                                                  b.get("plan", "starter"), env)
                    return self._send(200, {"checkout_url": url})
                if self.path == "/v1/run":
                    b = self._json()
                    if not str(b.get("task", "")).strip():
                        return self._send(400, {"error": "task required"})
                    try:
                        out = run_loop(store, user["id"], b["task"],
                                       b.get("providers", ["meta", "microsoft"]),
                                       mock, env)
                    except PermissionError:
                        return self._send(402, {
                            "error": "active paid subscription required",
                            "plans": "/v1/plans", "checkout": "/billing/checkout"})
                    return self._send(200, out)
                return self._send(404, {"error": "not found"})
            except (ValueError, KeyError) as exc:
                return self._send(400, {"error": str(exc)})
            except RuntimeError as exc:
                return self._send(501, {"error": str(exc)})

    return Handler


def main() -> None:
    env = dict(os.environ)
    store = Store(env.get("BUNDLE_DB", "./bundle.db"))
    port = int(env.get("BUNDLE_PORT", "8787"))
    print(f"SunSiteVR Recursive Intelligence on :{port} "
          f"(mock={env.get('BUNDLE_MOCK', '1') == '1'}) — proprietary, paid license only")
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(store, env)).serve_forever()


if __name__ == "__main__":
    main()
