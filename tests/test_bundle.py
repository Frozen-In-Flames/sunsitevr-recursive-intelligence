import hashlib
import hmac
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from recursive_intelligence import billing, providers  # noqa: E402
from recursive_intelligence.core import Store, run_loop, score  # noqa: E402
from recursive_intelligence.server import make_handler  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.uid = self.store.register("User@Example.com", "correct horse battery")

    def test_auth_roundtrip_and_bad_password(self):
        token = self.store.login("user@example.com", "correct horse battery")
        self.assertEqual(self.store.user_for_token(token)["id"], self.uid)
        with self.assertRaises(ValueError):
            self.store.login("user@example.com", "wrong password here")

    def test_paywall_no_subscription_no_run(self):
        with self.assertRaises(PermissionError):
            run_loop(self.store, self.uid, "write a plan", ["meta", "microsoft"], mock=True)

    def test_recursive_loop_improves_and_meters(self):
        self.store.grant(self.uid, "pro")
        before = self.store.subscription(self.uid)["credits"]
        out = run_loop(self.store, self.uid, "design a launch plan",
                       ["meta", "microsoft", "anthropic", "google", "openai",
                        "amazon", "xai"], mock=True)
        scores = [h["score"] for h in out["history"]]
        self.assertEqual(scores, sorted(scores))          # monotonic improvement
        self.assertGreaterEqual(out["score"], 0.9)        # reached threshold
        self.assertGreater(out["rounds"], 1)              # actually recursed
        self.assertEqual(before - self.store.subscription(self.uid)["credits"],
                         out["credits_used"])             # metered exactly
        critics = {h["critic"] for h in out["history"]}
        self.assertGreater(len(critics), 1)               # cross-provider critique

    def test_expired_subscription_blocked(self):
        self.store.grant(self.uid, "starter", days=-1)
        self.assertIsNone(self.store.subscription(self.uid))

    def test_score_caps_below_one(self):
        self.assertLess(score("revised evidence edge cases limits next steps", 9), 1.0)


class ProviderTests(unittest.TestCase):
    def test_best_api_bench_registry(self):
        reg = providers.registry({})
        self.assertEqual(set(reg), {"meta", "microsoft", "anthropic",
                                    "google", "openai", "amazon", "xai"})
        # Every slot works inside the loop; no decorative placeholders.
        self.assertEqual(set(reg), set(providers.GENERATIVE))
        for name in reg:
            self.assertTrue(providers.call(name, "hi", "generate", 1, mock=True))

    def test_removed_non_api_slots_refuse(self):
        # Companies without a usable intelligence API get no slot at all.
        for name in ("netflix", "apple"):
            self.assertNotIn(name, providers.registry({}))
            with self.assertRaises(ValueError):
                providers.call(name, "hi", "generate", 1, mock=True)

    def test_no_company_list_label(self):
        for rel in ("README.md", "LICENSE", "web/index.html", ".env.example"):
            text = (ROOT / rel).read_text()
            self.assertNotIn("FAANG", text, rel)
            self.assertNotIn("Netflix", text, rel)
        self.assertIn("Recursive Self-Improvement Meets Artificial "
                      "Super Intelligence", (ROOT / "README.md").read_text())

    def test_status_never_leaks_keys(self):
        env = {"META_API_KEY": "sk-secret-value", "META_MODEL": "m"}
        blob = json.dumps([p.status(False) for p in providers.registry(env).values()])
        self.assertNotIn("sk-secret-value", blob)


class BillingTests(unittest.TestCase):
    def test_webhook_signature_and_activation(self):
        store = Store(":memory:")
        uid = store.register("pay@example.com", "correct horse battery")
        payload = json.dumps({"type": "checkout.session.completed",
                              "data": {"object": {"metadata":
                                                  {"user_id": str(uid), "plan": "pro"}}}}).encode()
        ts = str(int(time.time()))
        sig = hmac.new(b"whsec_test", f"{ts}.".encode() + payload,
                       hashlib.sha256).hexdigest()
        event = billing.verify_webhook(payload, f"t={ts},v1={sig}", "whsec_test")
        self.assertEqual(billing.handle_event(store, event), "activated")
        self.assertEqual(store.subscription(uid)["plan"], "pro")
        with self.assertRaises(ValueError):
            billing.verify_webhook(payload, f"t={ts},v1=deadbeef", "whsec_test")


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = Store(":memory:")
        cls.env = {"BUNDLE_MOCK": "1", "BUNDLE_ADMIN_TOKEN": "admintest"}
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.store, cls.env))
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, path, body=None, token=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method="POST" if data else "GET",
                                   headers={"Content-Type": "application/json",
                                            **({"Authorization": f"Bearer {token}"} if token else {}),
                                            **(headers or {})})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_full_signed_paid_flow(self):
        code, _ = self.req("/v1/run", {"task": "x"})
        self.assertEqual(code, 401)                                   # signed out
        code, reg = self.req("/auth/register",
                             {"email": "a@b.com", "password": "correct horse battery"})
        self.assertEqual(code, 201)
        code, login = self.req("/auth/login",
                               {"email": "a@b.com", "password": "correct horse battery"})
        token = login["token"]
        code, body = self.req("/v1/run", {"task": "plan"}, token)
        self.assertEqual(code, 402)                                   # paywall
        code, _ = self.req("/admin/grant", {"user_id": reg["user_id"], "plan": "pro"},
                           headers={"X-Admin-Token": "admintest"})
        self.assertEqual(code, 200)
        code, out = self.req("/v1/run", {"task": "plan the launch",
                                         "providers": ["meta", "microsoft"]}, token)
        self.assertEqual(code, 200)
        self.assertGreaterEqual(out["score"], 0.9)
        code, prov = self.req("/v1/providers")
        self.assertEqual(len(prov["providers"]), 7)


class LicenseTests(unittest.TestCase):
    def test_proprietary_pay_to_use_license(self):
        text = (ROOT / "LICENSE").read_text()
        for phrase in ("NO LICENSE WITHOUT PAYMENT", "SunSiteVR LLC",
                       "non-sublicensable", "reverse engineer"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
