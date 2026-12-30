"""Free-tier abuse limits: email confirmation, Turnstile at sign-up, the free daily credit cap,
and the column migration that ships them to existing databases."""
from __future__ import annotations

import time

from sqlalchemy import create_engine, inspect, update
from sqlalchemy.engine import URL

from app import captcha, credits, verification
from app.db import SessionLocal, add_missing_columns
from app.models import User

PASSWORD = "correct horse battery"


async def signup(client, email: str, **extra) -> dict:
    r = await client.post("/auth/signup", json={"email": email, "password": PASSWORD, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def token_of(url: str) -> str:
    return url.split("token=", 1)[1]


async def balance(user_id: str) -> int:
    async with SessionLocal() as session:
        return await credits.balance_of(session, user_id)


async def test_credits_wait_for_email_confirmation(client, override):
    override("require_email_verification", True)
    body = await signup(client, "verify-me@example.com")
    user = body["user"]
    assert user["needs_verification"] is True and user["email_verified"] is False
    assert user["credits"] == 0
    # No email service in tests, so development hands the link back instead.
    assert body["verification"]["sent"] is False and body["verification"]["dev_url"]

    r = await client.post("/chat", json={"message": "hello"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_unverified"
    r = await client.post("/chat/enhance", json={"message": "make this better"})
    assert r.status_code == 403

    token = token_of(body["verification"]["dev_url"])
    r = await client.post("/auth/verify-email", json={"token": token})
    assert r.status_code == 200, r.text
    me = r.json()["user"]
    assert me["needs_verification"] is False and me["email_verified"] is True and me["credits"] == 50

    r = await client.post("/auth/verify-email", json={"token": token})  # a second click changes nothing
    assert r.json()["already_verified"] is True and r.json()["user"]["credits"] == 50

    r = await client.post("/chat", json={"message": "hello there"})
    assert r.status_code == 200, r.text


async def test_bad_tampered_and_expired_links_are_refused(client, override):
    override("require_email_verification", True)
    body = await signup(client, "links@example.com")
    user_id, expires, sig = token_of(body["verification"]["dev_url"]).split(".")
    for bad in ("nonsense-token-123", f"{user_id}.{expires}.{'0' * len(sig)}", f"{user_id}.{int(expires) + 1}.{sig}"):
        r = await client.post("/auth/verify-email", json={"token": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_token", bad

    async with SessionLocal() as session:
        user = await session.get(User, user_id)
        old = verification.make_token(user, now=time.time() - verification.TOKEN_TTL_S - 60)
    r = await client.post("/auth/verify-email", json={"token": old})
    assert r.status_code == 400 and r.json()["error"]["code"] == "expired_token"
    assert await balance(user_id) == 0


async def test_referral_credits_arrive_with_confirmation(client, override):
    referrer = (await signup(client, "referrer@example.com"))["user"]  # verification off: credits now
    async with SessionLocal() as session:  # referrals from the sign-up network itself don't count
        await session.execute(update(User).where(User.id == referrer["id"]).values(signup_ip="203.0.113.9"))
        await session.commit()
    assert await balance(referrer["id"]) == 50

    override("require_email_verification", True)
    client.cookies.clear()
    body = await signup(client, "referee@example.com", referral=referrer["referral_code"])
    assert body["user"]["credits"] == 0 and await balance(referrer["id"]) == 50

    r = await client.post("/auth/verify-email", json={"token": token_of(body["verification"]["dev_url"])})
    assert r.json()["user"]["credits"] == 100  # 50 welcome + 50 referral bonus
    assert await balance(referrer["id"]) == 100


async def test_admin_email_gets_rights_only_after_confirming(client, override):
    override("require_email_verification", True)
    override("admin_emails", ("vf-boss@example.com",))
    body = await signup(client, "vf-boss@example.com")
    assert body["user"]["is_admin"] is False
    r = await client.post("/auth/verify-email", json={"token": token_of(body["verification"]["dev_url"])})
    assert r.json()["user"]["is_admin"] is True


async def test_resending_the_link_is_rate_limited(client, override):
    override("require_email_verification", True)
    await signup(client, "resend@example.com")
    for _ in range(3):
        r = await client.post("/auth/resend-verification")
        assert r.status_code == 200 and r.json()["dev_url"]
    r = await client.post("/auth/resend-verification")
    assert r.status_code == 429


async def test_signups_per_network_per_day(client, override):
    override("signups_per_ip_per_day", 2)
    await signup(client, "net-1@example.com")
    client.cookies.clear()
    await signup(client, "net-2@example.com")
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": "net-3@example.com", "password": PASSWORD})
    assert r.status_code == 429


async def test_turnstile_guards_signup(client, override, monkeypatch):
    override("turnstile_secret_key", "test-secret")
    r = await client.post("/auth/signup", json={"email": "bot@example.com", "password": PASSWORD})
    assert r.status_code == 400 and r.json()["error"]["code"] == "captcha_required"

    async def fake_siteverify(token: str, ip: str) -> bool:
        return token == "good-token"

    monkeypatch.setattr(captcha, "_siteverify", fake_siteverify)
    r = await client.post("/auth/signup", json={"email": "bot@example.com", "password": PASSWORD, "turnstile_token": "bad"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "captcha_failed"
    await signup(client, "human@example.com", turnstile_token="good-token")


async def test_free_daily_credit_cap(client, override):
    override("admin_emails", ("someone-else@example.com",))  # nobody here becomes the dev admin
    override("free_daily_credit_cap", 1)
    await signup(client, "capped@example.com")
    r = await client.post("/chat", json={"message": "hi"})
    assert r.status_code == 200, r.text
    r = await client.post("/chat", json={"message": "hi again"})
    assert r.status_code == 429
    error = r.json()["error"]
    assert error["code"] == "daily_cap" and error["cap"] == 1 and error["upgrade"] is True


def test_missing_columns_are_added_to_old_databases(tmp_path):
    engine = create_engine(URL.create("sqlite", database=str(tmp_path / "old.db")))
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id VARCHAR(32) PRIMARY KEY, email VARCHAR(320), created_at DATETIME)")
        conn.exec_driver_sql("INSERT INTO users (id, email, created_at) VALUES ('u1', 'old@example.com', '2026-01-01 00:00:00')")
        added = add_missing_columns(conn)
    assert {"users.email_verified_at", "users.prefs", "users.is_guest", "users.plan_id"} <= set(added)
    with engine.connect() as conn:
        columns = {c["name"] for c in inspect(conn).get_columns("users")}
        row = conn.exec_driver_sql("SELECT is_guest, plan_id, credits FROM users").one()
        assert add_missing_columns(conn) == []  # running it again is a no-op
    assert {"email_verified_at", "prefs", "plan_id"} <= columns
    assert tuple(row) == (0, "free", 0)
    engine.dispose()
