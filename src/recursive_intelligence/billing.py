"""Stripe checkout + webhook activation. No card data ever touches this service."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request

from .core import PLANS, Store, plan_price_cents


def create_checkout(user_id: int, email: str, plan: str,
                    env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    if plan not in PLANS:
        raise ValueError("unknown plan")
    if not e.get("STRIPE_SECRET_KEY"):
        raise RuntimeError("billing not configured (STRIPE_SECRET_KEY unset)")
    data = urllib.parse.urlencode({
        "mode": "subscription",
        "customer_email": email,
        "success_url": e.get("BUNDLE_SUCCESS_URL", "https://sunsitevr.com/?subscribed=1"),
        "cancel_url": e.get("BUNDLE_CANCEL_URL", "https://sunsitevr.com/?subscribed=0"),
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][unit_amount]": str(plan_price_cents(plan, e)),
        "line_items[0][price_data][recurring][interval]": "month",
        "line_items[0][price_data][product_data][name]":
            f"SunSiteVR Recursive Intelligence ({plan})",
        "metadata[user_id]": str(user_id),
        "metadata[plan]": plan,
    }).encode()
    req = urllib.request.Request(
        "https://api.stripe.com/v1/checkout/sessions", data=data,
        headers={"Authorization": f"Bearer {e['STRIPE_SECRET_KEY']}"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())["url"]


def verify_webhook(payload: bytes, signature_header: str, secret: str,
                   tolerance: int = 300, now: float | None = None) -> dict:
    """Stripe-Signature verification (t=...,v1=...) without the Stripe SDK."""
    parts = dict(p.split("=", 1) for p in signature_header.split(",") if "=" in p)
    ts, sig = parts.get("t", ""), parts.get("v1", "")
    if not ts or not sig:
        raise ValueError("malformed Stripe-Signature")
    if abs((now or time.time()) - int(ts)) > tolerance:
        raise ValueError("webhook timestamp outside tolerance")
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload,
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise ValueError("webhook signature mismatch")
    return json.loads(payload.decode())


def handle_event(store: Store, event: dict) -> str:
    obj = event.get("data", {}).get("object", {})
    meta = obj.get("metadata", {}) or {}
    if event.get("type") == "checkout.session.completed" and meta.get("user_id"):
        store.grant(int(meta["user_id"]), meta.get("plan", "starter"),
                    source="stripe")
        store.audit(int(meta["user_id"]), "subscription:stripe-activated")
        return "activated"
    if event.get("type") in ("customer.subscription.deleted",
                             "invoice.payment_failed") and meta.get("user_id"):
        store.db.execute("UPDATE subscriptions SET status='inactive' WHERE user_id=?",
                         (int(meta["user_id"]),))
        store.db.commit()
        return "deactivated"
    return "ignored"
