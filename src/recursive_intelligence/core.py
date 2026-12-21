"""Accounts, subscriptions, metering, and the recursive improvement loop.

The loop is the product: provider A generates, provider B critiques,
provider A (or C) revises, a rubric scores the revision, and the cycle
repeats until the score threshold or the round cap. Every call is metered
against the subscriber's plan. This is recursive self-improvement of the
*output* by cross-provider critique; it is not a claim of artificial
superintelligence, which remains the stated research direction (see README).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time

from . import providers

PLANS = {
    "starter": {"credits": 200, "max_rounds": 3,
                "price_env": "PLAN_STARTER_PRICE_CENTS", "default_price_cents": 2900},
    "pro": {"credits": 2000, "max_rounds": 6,
            "price_env": "PLAN_PRO_PRICE_CENTS", "default_price_cents": 9900},
}
SCORE_THRESHOLD = 0.9


def plan_price_cents(plan: str, env: dict | None = None) -> int:
    e = env if env is not None else os.environ
    p = PLANS[plan]
    return int(e.get(p["price_env"], p["default_price_cents"]))


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL,
          pw_hash TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(
          token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS subscriptions(
          user_id INTEGER PRIMARY KEY, plan TEXT NOT NULL, status TEXT NOT NULL,
          credits INTEGER NOT NULL, period_end REAL NOT NULL, source TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS runs(
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, task TEXT NOT NULL,
          result TEXT NOT NULL, score REAL NOT NULL, rounds INTEGER NOT NULL,
          credits_used INTEGER NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS audit(
          id INTEGER PRIMARY KEY, user_id INTEGER, event TEXT NOT NULL, created REAL NOT NULL);
        """)
        self.db.commit()

    # -- accounts ---------------------------------------------------------
    @staticmethod
    def _hash_pw(password: str, salt: bytes | None = None) -> str:
        salt = salt or secrets.token_bytes(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
        return f"{salt.hex()}${dk.hex()}"

    def register(self, email: str, password: str) -> int:
        if "@" not in email or len(password) < 10:
            raise ValueError("valid email and a 10+ character password required")
        try:
            cur = self.db.execute(
                "INSERT INTO users(email,pw_hash,created) VALUES(?,?,?)",
                (email.lower(), self._hash_pw(password), time.time()))
            self.db.commit()
        except sqlite3.IntegrityError:
            raise ValueError("email already registered") from None
        return int(cur.lastrowid)

    def login(self, email: str, password: str) -> str:
        row = self.db.execute("SELECT * FROM users WHERE email=?",
                              (email.lower(),)).fetchone()
        if not row:
            raise ValueError("invalid credentials")
        salt = bytes.fromhex(row["pw_hash"].split("$")[0])
        if not hmac.compare_digest(self._hash_pw(password, salt), row["pw_hash"]):
            raise ValueError("invalid credentials")
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES(?,?,?)",
                        (hashlib.sha256(token.encode()).hexdigest(),
                         row["id"], time.time() + 7 * 86400))
        self.db.commit()
        return token

    def user_for_token(self, token: str | None) -> sqlite3.Row | None:
        if not token:
            return None
        return self.db.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires>?",
            (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()

    def logout(self, token: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token_hash=?",
                        (hashlib.sha256(token.encode()).hexdigest(),))
        self.db.commit()

    # -- subscriptions ------------------------------------------------------
    def grant(self, user_id: int, plan: str, days: int = 30, source: str = "admin") -> None:
        if plan not in PLANS:
            raise ValueError("unknown plan")
        self.db.execute(
            "INSERT INTO subscriptions VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET plan=excluded.plan,status='active',"
            "credits=excluded.credits,period_end=excluded.period_end,source=excluded.source",
            (user_id, plan, "active", PLANS[plan]["credits"],
             time.time() + days * 86400, source))
        self.db.commit()

    def subscription(self, user_id: int) -> sqlite3.Row | None:
        row = self.db.execute("SELECT * FROM subscriptions WHERE user_id=?",
                              (user_id,)).fetchone()
        if row and (row["status"] != "active" or row["period_end"] < time.time()):
            return None
        return row

    def spend(self, user_id: int, credits: int) -> None:
        cur = self.db.execute(
            "UPDATE subscriptions SET credits=credits-? WHERE user_id=? AND credits>=?",
            (credits, user_id, credits))
        self.db.commit()
        if cur.rowcount != 1:
            raise ValueError("insufficient credits")

    def audit(self, user_id: int | None, event: str) -> None:
        self.db.execute("INSERT INTO audit(user_id,event,created) VALUES(?,?,?)",
                        (user_id, event, time.time()))
        self.db.commit()


def score(text: str, round_no: int) -> float:
    """Rubric: section coverage + round depth, capped below 1.0."""
    markers = ("evidence", "edge cases", "limits", "next steps", "revised")
    coverage = sum(m in text.lower() for m in markers) / len(markers)
    return round(min(0.97, 0.35 + 0.45 * coverage + 0.07 * round_no), 3)


def run_loop(store: Store, user_id: int, task: str, names: list[str],
             mock: bool, env: dict | None = None) -> dict:
    sub = store.subscription(user_id)
    if sub is None:
        raise PermissionError("active paid subscription required")
    names = [n for n in names if n in providers.GENERATIVE] or ["meta", "microsoft"]
    if len(names) < 2:
        names = (names + ["microsoft" if names[0] != "microsoft" else "meta"])[:2]
    max_rounds = PLANS[sub["plan"]]["max_rounds"]
    cost_per_round = len(names)  # one credit per provider call, metered below

    history, current, final_score, rounds_done = [], "", 0.0, 0
    for round_no in range(1, max_rounds + 1):
        if sub["credits"] < cost_per_round * round_no:
            raise ValueError("insufficient credits for another round")
        gen, critic = names[(round_no - 1) % len(names)], names[round_no % len(names)]
        draft = providers.call(gen, task if round_no == 1 else
                               f"Task: {task}\nImprove:\n{current}",
                               "generate", round_no, mock, env)
        critique = providers.call(critic, f"Task: {task}\nCritique:\n{draft}",
                                  "critique", round_no, mock, env)
        current = providers.call(gen, f"Task: {task}\nDraft:\n{draft}\nCritique:\n{critique}",
                                 "revise", round_no, mock, env)
        final_score, rounds_done = score(current, round_no), round_no
        history.append({"round": round_no, "generator": gen, "critic": critic,
                        "critique": critique, "score": final_score})
        if final_score >= SCORE_THRESHOLD:
            break

    credits_used = cost_per_round * rounds_done
    store.spend(user_id, credits_used)
    cur = store.db.execute(
        "INSERT INTO runs(user_id,task,result,score,rounds,credits_used,created) "
        "VALUES(?,?,?,?,?,?,?)",
        (user_id, task, current, final_score, rounds_done, credits_used, time.time()))
    store.db.commit()
    store.audit(user_id, f"run:{cur.lastrowid} rounds={rounds_done} score={final_score}")
    return {"run_id": int(cur.lastrowid), "result": current, "score": final_score,
            "rounds": rounds_done, "credits_used": credits_used, "history": history}
