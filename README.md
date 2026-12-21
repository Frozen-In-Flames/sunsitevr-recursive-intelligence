# SunSiteVR Recursive Intelligence

## Recursive Self-Improvement Meets Artificial Super Intelligence

**Proprietary. No use without a current paid subscription or written license
from SunSiteVR LLC. See [LICENSE](LICENSE).**

The impressive part is not a company list. It is the loop: the strongest
intelligence APIs available, wired to generate, critique, and revise each
other's work recursively, bundled into one turnkey subscription for
signed-in users on SunSiteVR.com. Subscribers never bring an API key and
never see one: SunSiteVR operates the provider accounts server-side and
sells access to the combined service.

Providers are selected on capability alone. An API earns a slot only if it
can work inside the loop; companies without a usable intelligence API get
no placeholder slot, and when a better API exists outside any familiar
company list, it is used.

## The two things it combines

1. **Recursive self-improvement.** Provider A generates, provider B critiques,
   the draft is revised against the critique, a rubric scores it, and the
   cycle repeats across providers until the score threshold (0.90) or the
   plan's round cap. Every provider call is metered against plan credits.
2. **Cross-provider intelligence.** Independent model families check each
   other's work in one loop instead of the user juggling seven accounts,
   seven keys, and seven bills. No single provider grades its own homework
   unchecked: the critic rotates.

The prototype was proven manually in December 2026: Meta Muse + Microsoft
Azure, operated by hand, produced the working pattern. This service is that
pattern as APIs calling APIs, widened to the best available bench.

## Provider bench

Every slot is a working generative adapter. Nothing decorative.

| Company | API | Role |
|---|---|---|
| Meta | Meta Model API | generate / critique / revise (prototype pair) |
| Microsoft | Azure OpenAI | generate / critique / revise (prototype pair) |
| Anthropic | Claude API | critique / generate / revise |
| Google | Gemini API | generate / critique / revise |
| OpenAI | OpenAI API | generate / critique / revise |
| Amazon | AWS Bedrock via operator gateway | generate / critique / revise |
| xAI | Grok API | generate / critique / revise |

## Claims, implications, methods, proofs

- **Claim:** a signed-in subscriber with an active paid plan can run a
  cross-provider recursive improvement loop with no API key of their own.
  **Proof:** `tests/test_bundle.py` full HTTP flow (401 signed out, 402
  unpaid, 200 after activation), monotonic score improvement, exact metering.
- **Claim:** every registered provider can generate; there are no placeholder
  slots. **Proof:** registry test asserts the bench equals the generative set
  and that removed non-API slots refuse to run.
- **Claim:** provider keys never reach subscribers. **Proof:** status endpoint
  test asserts no key material in any response; keys exist only in server env.
- **Unproven / not claimed:** artificial superintelligence as a shipped
  property. The loop improves outputs measurably; ASI is the stated research
  direction the recursion is aimed at, not a claim about v0.2.0. Live
  provider quality is unproven until real keys are configured and measured
  against the rubric.
- **Compliance gate before selling:** each provider's terms govern whether
  operator-account access may be resold or pooled. Before charging users,
  confirm in writing (or via the provider's partner/reseller program) that
  this bundled-subscription model is permitted for every live slot, set real
  plan prices, and configure Stripe. The LICENSE already states provider
  terms prevail; this gate is operational, not paperwork to skip.

## Run

```sh
cp .env.example .env   # fill server-side keys; BUNDLE_MOCK=1 for dev
PYTHONPATH=src BUNDLE_MOCK=1 python3 -m recursive_intelligence.server   # :8787
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Endpoints: `GET /` dashboard, `GET /v1/providers`, `GET /v1/plans`,
`POST /auth/register|login|logout`, `GET /auth/me`,
`POST /billing/checkout` (Stripe), `POST /billing/webhook` (signature
verified, activates/deactivates), `POST /admin/grant` (manual paid
activation), `POST /v1/run` (402 until subscribed), `GET /v1/runs`.

## Deploy shape (SunSiteVR.com)

Container (`Dockerfile`) behind the SunSiteVR.com signed-in area; SQLite for
the first deployment, Postgres when concurrency demands it; provider keys in
the host secret manager; Stripe webhook pointed at `/billing/webhook`.
