"""The problems found in the security audit of 2026-12-24, each with a test so it stays fixed."""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from test_hands import FULL, Events, answer, context
from test_launch import PASSWORD, me, signup, stripe_event

from app import connect_here, credits, filestore, security, seed
from app.agent import loop, protocol
from app.agent.pc import run_pc
from app.config import MEDIA_DIR, Settings
from app.db import SessionLocal
from app.devices_hub import hub
from app.models import Conversation, Device, Message, SessionRow, Subscription, User, utcnow
from app.routes import billing, signin

HERE = Path(__file__).resolve()


def address(name: str) -> str:
    return f"{name}-{uuid.uuid4().hex[:8]}@example.com"


async def link_in(client, email: str):
    """What the owner of the address does: open the emailed link."""
    return await client.post("/auth/email-link/verify", json={"token": signin.make_link_token(email, "/chat")})


# ------------------------------------------------------------------ 1: a sign-in link only reaches its owner
async def test_a_link_is_shown_only_when_lumisk_answers_this_computer_alone(client, override):
    email = address("link")
    override("only_here", True)
    assert (await client.post("/auth/email-link", json={"email": email})).json()["dev_url"]
    override("only_here", False)  # opened to the network: whoever asks may be anyone
    assert (await client.post("/auth/email-link", json={"email": email})).json()["dev_url"] is None
    override("require_email_verification", True)
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": address("confirm"), "password": PASSWORD})
    assert r.json()["verification"]["dev_url"] is None


async def test_only_this_computer_can_be_connected_in_one_step(client, override):
    user = User(is_guest=False, email="someone@example.com")
    override("only_here", False)
    assert "own computer" in (connect_here.problem(user) or "")


# ------------------------------------------------------------------ 9: online always means production
@pytest.mark.parametrize("more, dev", [
    ({"app_env": "development"}, True), ({"app_env": "production"}, False), ({"app_env": "Production "}, False),
    ({"app_env": "prod"}, False), ({"app_env": "development", "hosted": True}, False),
    ({"app_env": "development", "public_url": "https://lumisk.example"}, False),
])
def test_online_is_never_test_mode(more, dev):
    assert Settings(**{"public_url": "http://localhost:3000", "hosted": False, **more}).is_dev is dev


# ------------------------------------------------------------------ 2: demo accounts
def test_no_demo_password_in_the_code():
    code = Path(seed.__file__).read_text(encoding="utf-8")
    assert not hasattr(seed, "DEMO_PASSWORD") and not re.search(r"SEED_PASSWORD\"\)\s*or\s*\"", code)
    assert seed.new_password() != seed.new_password() and len(seed.new_password()) >= 16


async def test_demo_accounts_open_only_on_this_computer(client, override):
    async with SessionLocal() as session:
        email = f"demo-{uuid.uuid4().hex[:6]}@demo.test"
        session.add(User(email=email, password_hash=security.hash_password(PASSWORD), is_guest=False, email_verified_at=utcnow()))
        await session.commit()
    override("only_here", False)
    client.cookies.clear()
    r = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    override("only_here", True)
    assert (await client.post("/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


# ------------------------------------------------------------------ 3: an account prepared by a stranger
async def test_proving_the_address_locks_out_whoever_prepared_the_account(client, override):
    override("require_email_verification", True)
    email = address("victim")
    user = await signup(client, email)  # a stranger, with a password they know
    stranger = dict(client.cookies)
    async with SessionLocal() as session:
        session.add(Device(user_id=user["id"], name="Stranger's PC", platform="windows", token_hash=uuid.uuid4().hex * 2))
        await session.commit()
    client.cookies.clear()
    assert (await link_in(client, email)).status_code == 200
    assert (await me(client))["email"] == email
    client.cookies.clear()
    client.cookies.update(stranger)
    assert (await client.get("/auth/me")).json()["user"] is None
    client.cookies.clear()
    assert (await client.post("/auth/login", json={"email": email, "password": PASSWORD})).status_code == 401
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Device).where(Device.user_id == user["id"])) == 0


async def test_your_own_password_stays_when_you_confirm_in_the_same_browser(client, override):
    override("require_email_verification", True)
    email = address("self")
    await signup(client, email)
    assert (await link_in(client, email)).status_code == 200  # still signed in as this account
    client.cookies.clear()
    assert (await client.post("/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


async def test_a_confirmed_account_keeps_its_password_and_sessions(client):
    email = address("settled")
    await signup(client, email)
    client.cookies.clear()
    assert (await link_in(client, email)).status_code == 200
    client.cookies.clear()
    assert (await client.post("/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


# ------------------------------------------------------------------ 4: after reading outside text
async def asked_for(user: str, call: protocol.ToolCall, *results: dict, outside: bool = True, version: str = "9.0.0") -> tuple[list, list]:
    """Run one action after outside text was read, say no when asked. Returns (questions, jobs the computer got)."""
    device = "dev-" + user
    hub.seen(device, user, "Laptop", "windows", {**FULL, "version": version}, True)
    em = Events()
    work = asyncio.create_task(run_pc(call, context(user, read_outside=outside), em, "t"))
    jobs = await answer(device, *results) if results else []
    for _ in range(100):
        if em.of("approval") or work.done():
            break
        await asyncio.sleep(0.01)
    questions = em.of("approval")
    for question in questions:
        hub.answer(user, question["approval_id"], False)
    if not questions and not work.done():
        work.cancel()  # it went to the computer without asking
    await asyncio.gather(work, return_exceptions=True)
    hub.forget(device)
    return questions, jobs


@pytest.mark.parametrize("action, body, attrs", [
    ("run", "dir", {}), ("delete", "", {"path": r"C:\Users\me\notes.txt"}), ("open", "", {"target": r"C:\x\setup.exe"}),
    ("open", "", {"target": "powershell"}), ("focus", "", {"title": "Windows PowerShell"}), ("keys", "win+r", {}),
    ("read", "", {"path": r"C:\Users\me\project\.env"}), ("write", "x", {"path": r"C:\Users\me\run.bat"}),
    ("move", "", {"from": r"C:\a.txt", "to": r"C:\Users\me\Start Menu\Programs\Startup\a.txt"}),
])
async def test_risky_actions_ask_after_outside_text(action, body, attrs):
    questions, jobs = await asked_for("o" + uuid.uuid4().hex[:6], protocol.ToolCall("pc", action, body, attrs))
    assert len(questions) == 1 and not jobs


async def test_everyday_actions_still_run_without_asking():
    ok = {"ok": True, "output": "done"}
    for call in (protocol.ToolCall("pc", "press", "", {"on": "Play"}), protocol.ToolCall("pc", "open", "", {"target": "notepad"}),
                 protocol.ToolCall("pc", "read", "", {"path": r"C:\Users\me\notes.txt"})):
        questions, jobs = await asked_for("e" + uuid.uuid4().hex[:6], call, ok)
        assert not questions and len(jobs) == 1
    questions, jobs = await asked_for("e" + uuid.uuid4().hex[:6], protocol.ToolCall("pc", "run", "dir", {}), ok, outside=False)
    assert not questions and len(jobs) == 1  # nothing from outside was read: full access works as before


async def test_replacing_a_file_asks_but_a_new_file_does_not():
    write = protocol.ToolCall("pc", "write", "report", {"path": r"C:\Users\me\report.md"})
    questions, jobs = await asked_for("w1", write, {"ok": True, "output": "Wrote it."})
    assert not questions and jobs[0]["args"]["careful"] is True
    held = {"ok": False, "output": "Not done yet.", "needs_ok": r"Replace the file C:\Users\me\report.md"}
    questions, _ = await asked_for("w2", write, held)
    assert len(questions) == 1 and "Replace" in questions[0]["text"]
    ctx = context("w4", read_outside=True, made_files={r"c:\users\me\report.md"})
    hub.seen("dev-w4", "w4", "Laptop", "windows", {**FULL, "version": "9.0.0"}, True)
    work = asyncio.create_task(run_pc(write, ctx, Events(), "t"))
    assert "careful" not in (await answer("dev-w4", {"ok": True, "output": "Wrote it."}))[0]["args"]  # its own file
    await work
    hub.forget("dev-w4")
    questions, jobs = await asked_for("w3", write, version="1.1.0")  # an older Link can't tell: ask first
    assert len(questions) == 1 and not jobs


async def test_reading_a_page_marks_the_job(monkeypatch):
    async def page(*_args, **_kwargs):
        return loop.web.Page(url="https://example.com", title="T", text="words", kind="html")

    async def allowed(*_args):
        return True

    monkeypatch.setattr(loop.web, "fetch_page", page)
    monkeypatch.setattr(loop, "_web_allowed", allowed)
    ctx = context("mark", read_outside=False)
    await loop.run_tool(protocol.ToolCall("browse", "https://example.com", "", {}), None, "", ctx, Events(), "t")
    assert ctx.read_outside is True


async def test_reading_a_window_or_a_download_marks_the_job():
    for action, attrs, body, marks in (("page", {}, "", True), ("read", {"path": r"C:\Users\me\Downloads\a.txt"}, "", True),
                                       ("run", {}, "curl https://example.com", True), ("read", {"path": r"C:\work\a.txt"}, "", False),
                                       ("press", {"on": "Play"}, "", False)):
        user = "m" + uuid.uuid4().hex[:6]
        hub.seen("dev-" + user, user, "Laptop", "windows", {**FULL, "version": "9.0.0"}, True)
        ctx = context(user, read_outside=False)
        work = asyncio.create_task(run_pc(protocol.ToolCall("pc", action, body, attrs), ctx, Events(), "t"))
        await answer("dev-" + user, {"ok": True, "output": "text"})
        await work
        hub.forget("dev-" + user)
        assert ctx.read_outside is marks, action


# ------------------------------------------------------------------ 5: deleting an account
async def test_an_account_without_a_password_can_be_deleted_right_after_signing_in(client):
    email = address("nopass")
    assert (await link_in(client, email)).status_code == 200
    user = await me(client)
    assert user["has_password"] is False
    r = await client.post("/auth/delete-account", json={"email": "someone@else.com"})
    assert r.status_code == 401
    async with SessionLocal() as session:
        row = await session.scalar(select(SessionRow).where(SessionRow.user_id == user["id"]))
        row.created_at = utcnow() - timedelta(hours=2)
        await session.commit()
    r = await client.post("/auth/delete-account", json={"email": email})
    assert r.status_code == 403 and r.json()["error"]["code"] == "sign_in_again"
    assert (await link_in(client, email)).status_code == 200
    assert (await client.post("/auth/delete-account", json={"email": email.upper()})).status_code == 200
    async with SessionLocal() as session:
        assert await session.get(User, user["id"]) is None


async def test_an_account_with_a_password_still_needs_it(client):
    email = address("pass")
    user = await signup(client, email)
    assert user["has_password"] is True
    assert (await client.post("/auth/delete-account", json={"email": email})).status_code == 401
    assert (await client.post("/auth/delete-account", json={"password": PASSWORD})).status_code == 200


async def picture(user_id: str, *, saved: bool = True, share: str | None = None, owner_row: bool = True) -> str:
    name = f"{uuid.uuid4().hex}.png"
    if owner_row:
        await filestore.save(filestore.MEDIA, name, b"\x89PNG", owner=user_id)
    else:  # made before pictures had an owner
        (MEDIA_DIR / name).write_bytes(b"\x89PNG")
    if saved:
        url = f"/api/engine/media/{name}"
        async with SessionLocal() as session:
            chat = Conversation(user_id=user_id, share_id=share)
            session.add(chat)
            await session.flush()
            session.add(Message(conversation_id=chat.id, role="assistant", content=f"![a]({url})", meta={"images": [{"url": url}]}))
            await session.commit()
    return name


async def test_made_pictures_go_with_the_account_and_only_those(client):
    other = await signup(client, address("other"))
    theirs = await picture(other["id"])
    user = await signup(client, address("painter"))
    new, old = await picture(user["id"]), await picture(user["id"], owner_row=False)
    async with SessionLocal() as session:  # pasting someone's link must not let you delete their picture
        chat = Conversation(user_id=user["id"])
        session.add(chat)
        await session.flush()
        session.add(Message(conversation_id=chat.id, role="user", content=f"/api/engine/media/{theirs}", meta={}))
        session.add(Message(conversation_id=chat.id, role="assistant", content=f"/api/engine/media/{theirs}",
                            meta={"images": [{"url": f"/api/engine/media/{theirs}"}]}))
        await session.commit()
    assert (await client.post("/auth/delete-account", json={"password": PASSWORD})).status_code == 200
    assert not (MEDIA_DIR / new).exists() and not (MEDIA_DIR / old).exists() and (MEDIA_DIR / theirs).exists()


# ------------------------------------------------------------------ 16: made pictures are private
async def test_a_picture_opens_for_its_owner_and_in_a_shared_chat_only(client):
    user = await signup(client, address("owner"))
    private, fresh, old = await picture(user["id"]), await picture(user["id"], saved=False), await picture(user["id"], owner_row=False)
    shared = await picture(user["id"], share=uuid.uuid4().hex)
    for name in (private, fresh, old, shared):
        r = await client.get(f"/media/{name}")
        assert r.status_code == 200 and "private" in r.headers["cache-control"]
    client.cookies.clear()
    for name, status in ((private, 404), (fresh, 404), (old, 404), (shared, 200)):
        assert (await client.get(f"/media/{name}")).status_code == status
    await signup(client, address("visitor"))
    assert (await client.get(f"/media/{private}")).status_code == 404


async def test_a_guests_pictures_come_along_when_they_sign_in(client):
    email = address("comes")
    await signup(client, email)
    client.cookies.clear()
    guest = (await client.post("/auth/guest")).json()["user"]
    name = await picture(guest["id"])
    assert (await client.post("/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200
    assert (await client.get(f"/media/{name}")).status_code == 200


# ------------------------------------------------------------------ 8: important events are written down
async def test_important_events_are_logged_without_personal_details(client, caplog):
    email = address("logged")
    user = await signup(client, email)
    with caplog.at_level(logging.INFO, logger="engine.security"):
        assert (await client.post("/auth/login", json={"email": email, "password": "wrong password"})).status_code == 401
        async with SessionLocal() as session:
            row = await session.get(User, user["id"])
            row.is_admin = True
            await session.commit()
        await client.put("/admin/weights", json={})
        code = (await client.post("/devices/pair-code")).json()["code"]
        assert (await client.post("/devices/pair", json={"code": code, "name": "Laptop", "report": {}})).status_code == 200
        assert (await client.post("/auth/delete-account", json={"password": PASSWORD})).status_code == 200
    text = "\n".join(r.getMessage() for r in caplog.records if r.name == "engine.security")
    for event in ("login_failed", "admin_change", "computer_connected", "account_deleted"):
        assert event in text, event
    assert user["id"] in text and email not in text and PASSWORD not in text and "127.0.0.1" not in text


# ------------------------------------------------------------------ 10: refunded or disputed plans
async def subscriber(client, monkeypatch, tag: str, replies: dict | None = None) -> tuple[dict, list]:
    user = await signup(client, address(tag))
    calls: list[tuple[str, str]] = []
    invoice = {"id": f"in_{tag}", "customer": f"cus_{tag}", "subscription": f"sub_{tag}", "lines": {"data": [{"quantity": 1}]}}
    known = {f"invoices/in_{tag}": invoice, f"charges/ch_{tag}": {"id": f"ch_{tag}", "customer": f"cus_{tag}", "invoice": f"in_{tag}",
                                                               "amount": 19900, "metadata": {}}, **(replies or {})}

    async def fake_stripe(method: str, path: str, data=None) -> dict:
        calls.append((method, path))
        return known.get(path, {})

    monkeypatch.setattr(billing, "_stripe", fake_stripe)
    await stripe_event(client, "checkout.session.completed", {
        "id": f"cs_{tag}", "mode": "subscription", "subscription": f"sub_{tag}", "customer": f"cus_{tag}", "payment_status": "paid",
        "client_reference_id": user["id"], "metadata": {"user_id": user["id"], "plan_id": "pro", "interval": "month"}})
    before = (await me(client))["credits"]
    await stripe_event(client, "invoice.paid", invoice)
    now = await me(client)
    assert now["plan_id"] == "pro" and now["credits"] > before
    now["before"] = before
    return now, calls


async def test_a_fully_refunded_plan_ends_and_gives_its_credits_back_once(client, monkeypatch):
    user, calls = await subscriber(client, monkeypatch, "ref1")
    charge = {"id": "ch_ref1", "customer": "cus_ref1", "invoice": "in_ref1", "amount": 19900, "amount_refunded": 5000, "metadata": {}}
    await stripe_event(client, "charge.refunded", charge)
    assert (await me(client))["plan_id"] == "pro"  # part of the money: a goodwill refund, nothing changes
    for _ in range(2):
        await stripe_event(client, "charge.refunded", {**charge, "amount_refunded": 19900})
    after = await me(client)
    assert after["plan_id"] == "free" and after["credits"] == user["before"]
    assert calls.count(("DELETE", "subscriptions/sub_ref1")) == 1


async def test_newer_stripe_messages_find_the_plan_through_the_payment(client, monkeypatch):
    lookup = "invoice_payments?payment[type]=payment_intent&payment[payment_intent]=pi_ref2&limit=1"
    await subscriber(client, monkeypatch, "ref2", {lookup: {"data": [{"invoice": "in_ref2"}]}})
    await stripe_event(client, "charge.refunded", {"id": "ch_ref2", "customer": "cus_ref2", "payment_intent": "pi_ref2",
                                                   "amount": 19900, "amount_refunded": 19900, "metadata": {}})
    assert (await me(client))["plan_id"] == "free"


async def test_a_disputed_plan_ends(client, monkeypatch):
    user, _ = await subscriber(client, monkeypatch, "dis1")
    await stripe_event(client, "charge.dispute.created", {"id": "dp_dis1", "charge": "ch_dis1", "amount": 19900})
    after = await me(client)
    assert after["plan_id"] == "free" and after["credits"] == user["before"]
    async with SessionLocal() as session:
        row = await session.scalar(select(Subscription).where(Subscription.external_id == "sub_dis1"))
        assert row.status == "canceled"


async def test_an_old_refund_does_not_end_a_different_plan(client, monkeypatch):
    await subscriber(client, monkeypatch, "old1", {"invoices/in_before": {"id": "in_before", "subscription": "sub_before"}})
    await stripe_event(client, "charge.refunded", {"id": "ch_before", "customer": "cus_old1", "invoice": "in_before",
                                                   "amount": 19900, "amount_refunded": 19900, "metadata": {}})
    assert (await me(client))["plan_id"] == "pro"


async def test_a_disputed_credit_pack_takes_its_credits_back_once(client, monkeypatch):
    user = await signup(client, address("pack"))
    meta = {"user_id": user["id"], "topup_id": "topup_500", "credits": 500}
    charge = {"id": "ch_dpack", "amount": 500, "metadata": meta}

    async def fake_stripe(_method: str, _path: str, data=None) -> dict:
        return charge

    monkeypatch.setattr(billing, "_stripe", fake_stripe)
    await stripe_event(client, "checkout.session.completed", {
        "id": "cs_dpack", "mode": "payment", "payment_status": "paid", "client_reference_id": user["id"], "metadata": meta})
    await stripe_event(client, "charge.dispute.created", {"id": "dp_pack", "charge": "ch_dpack", "amount": 500})
    await stripe_event(client, "charge.refunded", {**charge, "amount_refunded": 500})
    async with SessionLocal() as session:
        assert await credits.balance_of(session, user["id"]) == 50


# ------------------------------------------------------------------ 11: fixed versions
def test_every_engine_package_has_a_fixed_version():
    folder = HERE.parents[1]
    lines = [line.split("#")[0].strip() for line in (folder / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    assert "-c constraints.txt" in lines
    names = [re.split(r"[\[=<>; ]", line)[0].lower() for line in lines if line and not line.startswith("-")]
    fixed = dict(line.lower().split("==") for line in (folder / "constraints.txt").read_text(encoding="utf-8").splitlines()
                 if line and not line.startswith("#"))
    assert names and all(name in fixed for name in names)


# ------------------------------------------------------------------ 14: signing in stays on this site
@pytest.mark.parametrize("raw", ["//evil.example", "/\\evil.example", "/\t/evil.example", "/\n/evil.example", "\t//evil.example",
                                 "https://evil.example", "/ok\r\nSet-Cookie: a=b", "javascript:alert(1)", "", None])
def test_other_sites_are_never_next(raw):
    assert signin.safe_next(raw) == "/chat"


def test_a_page_of_this_site_is_next():
    assert signin.safe_next("/projects/abc?tab=files#top") == "/projects/abc?tab=files#top"


# ------------------------------------------------------------------ 19: signing in takes as long for an unknown address
async def test_an_unknown_address_costs_the_same_work(client, monkeypatch):
    done: list[int] = []
    real = security.hashlib.pbkdf2_hmac
    monkeypatch.setattr(security.hashlib, "pbkdf2_hmac", lambda *a, **k: (done.append(a[3]), real(*a, **k))[1])
    r = await client.post("/auth/login", json={"email": address("nobody"), "password": PASSWORD})
    assert r.status_code == 401 and done == [security._PBKDF2_ITERATIONS]
