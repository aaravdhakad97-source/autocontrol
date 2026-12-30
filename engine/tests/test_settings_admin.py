"""Settings-page and admin-dashboard endpoints: ledger rows, data export, account
deletion, plan limits, and the admin API (access control and every write action).

Named to sort after test_api.py, which expects the first account in development
to become the admin.
"""
from __future__ import annotations

import json

import httpx
from sqlalchemy import update

from app.db import SessionLocal
from app.models import Subscription, User
from app.plans import PLANS
from app.routes.chat import _limits, requests_per_minute

PASSWORD = "correct horse battery"


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            events.append((name, data))
    return events


def done_of(events: list[tuple[str, dict]]) -> dict:
    found = [data for name, data in events if name == "done"]
    assert found, f"no done event: {[d for n, d in events if n == 'error']}"
    return found[0]


async def signup(client, email: str) -> dict:
    r = await client.post("/auth/signup", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["user"]


async def set_admin(user_id: str, value: bool) -> None:
    async with SessionLocal() as session:
        await session.execute(update(User).where(User.id == user_id).values(is_admin=value))
        await session.commit()


async def test_ledger_rows_carry_the_task_id(client):
    await signup(client, "ledger@example.com")
    r = await client.post("/chat", json={"message": "hello, how are you today?"})
    done = done_of(parse_sse(r.text))
    entries = (await client.get("/billing/ledger")).json()["entries"]
    request_rows = [e for e in entries if e["task_id"]]
    assert request_rows and "reserve" in {e["kind"] for e in request_rows}
    assert len({e["task_id"] for e in request_rows}) == 1
    # hold + settle add up to exactly what the answer cost
    assert -sum(e["delta"] for e in request_rows) == done["credits_charged"]
    assert next(e for e in entries if e["kind"] == "signup")["task_id"] is None


async def test_export_contains_profile_and_conversations(client):
    await signup(client, "exporter@example.com")
    await client.post("/chat", json={"message": "hello there"})
    r = await client.get("/auth/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["profile"]["email"] == "exporter@example.com"
    assert data["conversations"][0]["messages"][0]["role"] == "user"
    assert data["credit_ledger"]


async def test_delete_account_checks_password_and_live_subscription(client):
    user = await signup(client, "leaver@example.com")
    r = await client.post("/auth/delete-account", json={"password": "not my password"})
    assert r.status_code == 401

    async with SessionLocal() as session:
        session.add(Subscription(user_id=user["id"], plan_id="pro", status="active", provider="stripe", external_id="sub_test_leaver"))
        await session.commit()
    r = await client.post("/auth/delete-account", json={"password": PASSWORD})
    assert r.status_code == 409 and r.json()["error"]["code"] == "active_subscription"

    async with SessionLocal() as session:  # cancelled in the billing portal: no further charges
        await session.execute(update(Subscription).where(Subscription.user_id == user["id"]).values(cancel_at_period_end=True))
        await session.commit()
    r = await client.post("/auth/delete-account", json={"password": PASSWORD})
    assert r.status_code == 200
    assert (await client.get("/auth/me")).json()["user"] is None
    async with SessionLocal() as session:
        assert await session.get(User, user["id"]) is None


async def test_seed_creates_demo_logins_once(client):
    from app.seed import new_password, seed

    password = new_password()
    assert set(await seed(password)) == {"admin@demo.test", "user@demo.test"}
    assert await seed() == []  # idempotent
    r = await client.post("/auth/login", json={"email": "admin@demo.test", "password": password})
    assert r.status_code == 200 and r.json()["user"]["is_admin"] is True
    assert (await client.get("/admin/overview")).status_code == 200


def test_paid_plans_get_higher_limits():
    guest, member = User(is_guest=True), User(is_guest=False)
    assert requests_per_minute(guest, PLANS["free"]) == 6
    assert requests_per_minute(member, PLANS["free"]) == 20
    assert requests_per_minute(member, PLANS["pro"]) == 40
    assert requests_per_minute(member, PLANS["ultra"]) == 60
    assert [_limits(member, PLANS[p])[2] for p in ("free", "pro", "ultra", "team")] == [2, 4, 6, 6]


async def test_admin_api_is_admins_only(client):
    member = await signup(client, "not-admin@example.com")
    await set_admin(member["id"], False)
    for path in ("/admin/whoami", "/admin/overview", "/admin/providers", "/admin/models", "/admin/users", "/admin/routing",
                 "/admin/errors"):
        r = await client.get(path)
        assert r.status_code == 403, path
    r = await client.post(f"/admin/users/{member['id']}/credits", json={"amount": 1000})
    assert r.status_code == 403
    client.cookies.clear()  # signed out: the admin page's server check gets a plain no
    assert (await client.get("/admin/whoami")).status_code == 401


async def test_admin_dashboard_reads_and_writes(client, app):
    admin = await signup(client, "boss@example.com")
    await set_admin(admin["id"], True)
    assert (await client.get("/admin/whoami")).json() == {"admin": True}

    overview = (await client.get("/admin/overview")).json()
    assert overview["mock_mode"] is True and len(overview["daily"]) == 14

    providers = (await client.get("/admin/providers")).json()
    sim = next(p for p in providers["providers"] if p["is_mock"])
    assert sim["simulator"] is not None and providers["catalog"]
    r = await client.post("/admin/simulator", json={"provider_id": sim["id"], "outage": True, "failure_rate": 0.5})
    assert r.json()["provider"]["simulator"] == {"outage": True, "failure_rate": 0.5, "reject_key": False}
    r = await client.post("/admin/simulator", json={"provider_id": sim["id"], "outage": False, "failure_rate": 0})
    assert r.json()["provider"]["simulator"]["outage"] is False

    r = await client.post(f"/admin/providers/{sim['id']}/kill", json={"killed": True})
    assert r.json()["killed"] is True
    r = await client.post(f"/admin/providers/{sim['id']}/kill", json={"killed": False})
    assert r.json()["killed"] is False

    original = (await client.get("/admin/weights")).json()["weights"]
    assert (await client.put("/admin/weights", json={"quality": 0, "reliability": 0, "speed": 0, "cost": 0})).status_code == 400
    r = await client.put("/admin/weights", json={"quality": 0.7, "reliability": 0.1, "speed": 0.1, "cost": 0.1})
    assert r.status_code == 200
    assert (await client.put("/admin/weights", json=original)).status_code == 200

    models = (await client.get("/admin/models")).json()["models"]
    for m in models:  # the table renders quality as one number; the router's profile rides along
        assert isinstance(m["quality"], float) and 0 <= m["quality"] <= 1, m["id"]
        assert m["best_task"] in m["quality_by_task"]
    target = models[0]["id"]
    await client.post("/admin/models/toggle", json={"model_id": target, "enabled": False})
    after = (await client.get("/admin/models")).json()["models"]
    assert next(m for m in after if m["id"] == target)["enabled"] is False
    await client.post("/admin/models/toggle", json={"model_id": target, "enabled": True})

    # A second browser: signing up on the admin's client would replace the admin's session.
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as other:
        member = await signup(other, "customer@example.com")
    found = (await client.get("/admin/users", params={"q": "customer@"})).json()["users"]
    assert [u["id"] for u in found] == [member["id"]]
    r = await client.post(f"/admin/users/{member['id']}/credits", json={"amount": 25, "note": "goodwill"})
    assert r.json()["credits"] == member["credits"] + 25
    r = await client.post(f"/admin/users/{member['id']}/credits", json={"amount": -100_000})
    assert r.status_code == 400  # the ledger never goes negative
    r = await client.post(f"/admin/users/{member['id']}/plan", json={"plan_id": "pro"})
    assert r.json()["plan_id"] == "pro"
    r = await client.post(f"/admin/users/{member['id']}/flag", json={"flag": "testing flags"})
    assert r.json()["abuse_flag"] == "testing flags"
    r = await client.post(f"/admin/users/{member['id']}/flag", json={"flag": None})
    assert r.json()["abuse_flag"] is None

    assert (await client.get("/admin/routing")).status_code == 200
    errors = (await client.get("/admin/errors")).json()
    assert {"failed_calls", "health_events", "failed_tasks"} <= set(errors)
