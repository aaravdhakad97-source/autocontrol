"""Launch checklist tests: payment flow (subscribe, upgrade, failed card, cancel, refund),
failover from a rejected key, refunds for failed jobs, and the "no user code runs here" guard."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time
import uuid
from pathlib import Path

import app as engine_app
from app import credits
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Subscription, User
from app.plans import MARGIN, PLANS, TOPUPS, USD_PER_CREDIT
from app.providers.base import ProviderError
from app.providers.registry import registry
from app.routes import billing

REPO = Path(engine_app.__file__).resolve().parents[2]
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


async def signup(client, email: str) -> dict:
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["user"]


async def me(client) -> dict:
    return (await client.get("/auth/me")).json()["user"]


async def stripe_event(client, kind: str, obj: dict) -> dict:
    """Deliver a signed webhook, as Stripe would (each delivery gets a new event id)."""
    payload = json.dumps({"id": f"evt_{uuid.uuid4().hex}", "type": kind, "data": {"object": obj}}).encode()
    stamp = str(int(time.time()))
    sig = hmac.new(b"whsec_test", stamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
    r = await client.post("/billing/webhook", content=payload, headers={"stripe-signature": f"t={stamp},v1={sig}"})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ payments
async def test_subscribe_upgrade_failed_card_and_cancel(client, monkeypatch):
    user = await signup(client, "subscriber@example.com")
    calls: list[tuple[str, str]] = []

    async def fake_stripe(method: str, path: str, data=None) -> dict:
        calls.append((method, path))
        return {}

    monkeypatch.setattr(billing, "_stripe", fake_stripe)
    meta = {"user_id": user["id"], "interval": "month"}

    # Subscribe to Pro, then the first invoice is paid (delivered twice: credits arrive once).
    await stripe_event(client, "checkout.session.completed", {
        "id": "cs_pro", "mode": "subscription", "subscription": "sub_pro", "customer": "cus_flow",
        "client_reference_id": user["id"], "metadata": {**meta, "plan_id": "pro"}})
    invoice = {"id": "in_pro_1", "subscription": "sub_pro", "customer": "cus_flow",
               "lines": {"data": [{"quantity": 1, "period": {"end": int(time.time()) + 30 * 86_400}}]}}
    await stripe_event(client, "invoice.paid", invoice)
    await stripe_event(client, "invoice.paid", invoice)
    account = await me(client)
    assert account["plan_id"] == "pro" and account["credits"] == 50 + 2_000

    # Upgrade to Ultra through a new checkout: the Pro subscription is cancelled at Stripe, prorated.
    await stripe_event(client, "checkout.session.completed", {
        "id": "cs_ultra", "mode": "subscription", "subscription": "sub_ultra", "customer": "cus_flow",
        "client_reference_id": user["id"], "metadata": {**meta, "plan_id": "ultra"}})
    assert ("DELETE", "subscriptions/sub_pro?prorate=true") in calls
    await stripe_event(client, "customer.subscription.deleted", {
        "id": "sub_pro", "customer": "cus_flow", "status": "canceled", "metadata": {**meta, "plan_id": "pro"}})
    assert (await me(client))["plan_id"] == "ultra"

    # A renewal fails: past due, the plan stays while Stripe retries the card.
    await stripe_event(client, "invoice.payment_failed", {"id": "in_ultra_2", "subscription": "sub_ultra", "customer": "cus_flow"})
    account = await me(client)
    assert account["plan_id"] == "ultra" and account["subscription"]["status"] == "past_due"

    # Stripe gives up (or the customer cancels): back to Free, credits already paid for stay.
    credits_before = account["credits"]
    await stripe_event(client, "customer.subscription.deleted", {
        "id": "sub_ultra", "customer": "cus_flow", "status": "canceled", "metadata": {**meta, "plan_id": "ultra"}})
    account = await me(client)
    assert account["plan_id"] == "free" and account["subscription"] is None and account["credits"] == credits_before


async def test_refunded_credit_pack_takes_its_credits_back_once(client):
    user = await signup(client, "refund@example.com")
    meta = {"user_id": user["id"], "topup_id": "topup_500", "credits": 500}
    await stripe_event(client, "checkout.session.completed", {
        "id": "cs_pack", "mode": "payment", "payment_status": "paid", "client_reference_id": user["id"], "metadata": meta})
    assert (await me(client))["credits"] == 550

    charge = {"id": "ch_pack", "amount": 500, "amount_refunded": 250, "metadata": meta}
    await stripe_event(client, "charge.refunded", charge)
    await stripe_event(client, "charge.refunded", charge)  # re-delivered: no second clawback
    assert (await me(client))["credits"] == 300
    await stripe_event(client, "charge.refunded", {**charge, "amount_refunded": 500})
    assert (await me(client))["credits"] == 50


async def test_a_bank_payment_counts_when_the_money_arrives(client):
    user = await signup(client, "bank@example.com")
    pack = {"id": "cs_bank", "mode": "payment", "payment_status": "unpaid", "client_reference_id": user["id"],
            "metadata": {"user_id": user["id"], "topup_id": "topup_500", "credits": 500}}
    await stripe_event(client, "checkout.session.completed", pack)
    assert (await me(client))["credits"] == 50
    await stripe_event(client, "checkout.session.async_payment_succeeded", {**pack, "payment_status": "paid"})
    await stripe_event(client, "checkout.session.async_payment_succeeded", {**pack, "payment_status": "paid"})
    assert (await me(client))["credits"] == 550

    await stripe_event(client, "checkout.session.completed", {
        "id": "cs_bank_sub", "mode": "subscription", "payment_status": "unpaid", "subscription": "sub_bank",
        "client_reference_id": user["id"], "metadata": {"user_id": user["id"], "plan_id": "pro", "interval": "month"}})
    assert (await me(client))["plan_id"] == "free"


async def test_a_late_message_never_brings_an_ended_plan_back(client):
    user = await signup(client, "late-message@example.com")
    sub = {"id": "sub_late", "customer": "cus_late", "status": "active",
           "metadata": {"user_id": user["id"], "plan_id": "pro", "interval": "month"}}
    await stripe_event(client, "customer.subscription.created", sub)
    assert (await me(client))["plan_id"] == "pro"
    await stripe_event(client, "customer.subscription.deleted", {**sub, "status": "canceled"})
    await stripe_event(client, "customer.subscription.updated", sub)
    await stripe_event(client, "invoice.paid", {"id": "in_late", "subscription": "sub_late", "customer": "cus_late", "lines": {"data": []}})
    account = await me(client)
    assert account["plan_id"] == "free" and account["subscription"] is None


def test_cheap_plans_give_more_than_free_and_every_price_covers_its_credits():
    free = PLANS["free"]
    paid = [p for p in PLANS.values() if p.id != "free"]
    for p in paid:
        assert p.monthly_credits + 30 * p.daily_credits > free.signup_credits + 30 * free.daily_credits, p.id
        assert p.price("inr", "month") > 0 and p.price("inr", "year") < 12 * p.price("inr", "month")
        assert p.price("usd", "year") < 12 * p.price("usd", "month")
        # The most those credits can cost in models, at 1/3 of a cent each and a careful 100 rupees to the dollar.
        cost = (p.monthly_credits + 30 * p.daily_credits) * USD_PER_CREDIT / MARGIN
        assert cost * 100 <= p.price("usd", "month") and cost * 100 * 100 <= p.price("inr", "month") * 1.01, p.id
    assert all(t["credits"] * USD_PER_CREDIT / MARGIN * 100 * 100 < t["price_inr"] for t in TOPUPS)


async def test_messages_that_arrive_at_the_same_moment_save_a_plan_once(client):
    """Stripe sends them together after a payment. A second copy would outlive a cancellation."""
    user = await signup(client, "together@example.com")
    for n in range(4):
        meta = {"user_id": user["id"], "plan_id": "mini", "interval": "year"}
        sub = f"sub_together_{n}"
        invoice = {"id": f"in_together_{n}", "customer": "cus_together", "subscription": sub, "lines": {"data": [{"quantity": 1}]}}
        await asyncio.gather(
            stripe_event(client, "checkout.session.completed", {
                "id": f"cs_together_{n}", "mode": "subscription", "payment_status": "paid", "subscription": sub,
                "customer": "cus_together", "client_reference_id": user["id"], "metadata": meta}),
            stripe_event(client, "customer.subscription.created", {
                "id": sub, "customer": "cus_together", "status": "active", "metadata": meta}))
        await stripe_event(client, "invoice.paid", invoice)
        await me(client)  # a yearly plan's credits are also topped up here
        async with SessionLocal() as session:
            rows = (await session.execute(select(Subscription).where(Subscription.external_id == sub))).scalars().all()
        assert len(rows) == 1
        await stripe_event(client, "customer.subscription.deleted", {"id": sub, "customer": "cus_together", "status": "canceled", "metadata": meta})
        account = await me(client)
        assert account["plan_id"] == "free" and account["credits"] == 50 + 300 * (n + 1)


async def test_rupee_checkout_and_the_upi_limit(client, monkeypatch, override):
    user = await signup(client, "rupees@example.com")
    sent: list[dict] = []
    customer = {"currency": "inr"}

    async def fake_stripe(method: str, path: str, data=None) -> dict:
        if path == "checkout/sessions":
            sent.append(data)
            return {"url": "https://checkout.stripe.com/test"}
        if path == "payment_method_configurations":
            return {"data": [{"is_default": True, "upi": {"available": True}}]}
        return customer

    override("stripe_secret_key", "sk_test_x")
    monkeypatch.setattr(billing, "_stripe", fake_stripe)

    async def buy(**body) -> dict:
        r = await client.post("/billing/checkout", json=body)
        assert r.status_code == 200, r.text
        return sent[-1]

    pack = await buy(topup_id="topup_100", currency="inr")
    assert pack["line_items"][0]["price_data"]["currency"] == "inr" and pack["line_items"][0]["price_data"]["unit_amount"] == 9_900
    mini = await buy(plan_id="mini", currency="inr")
    assert mini["line_items"][0]["price_data"]["unit_amount"] == 19_900 and "allowed_payment_method_types" not in mini
    ultra = await buy(plan_id="ultra", interval="year", currency="inr")  # over 15,000 rupees: UPI can't renew it
    assert ultra["allowed_payment_method_types"] == ["card"]
    by_upi = await buy(plan_id="mini", currency="inr", method="upi")
    assert by_upi["allowed_payment_method_types"] == ["upi"] and by_upi["cancel_url"].endswith("/pay?checkout=cancelled")
    opened = len(sent)
    for body in ({"plan_id": "mini", "currency": "usd"}, {"plan_id": "ultra", "interval": "year", "currency": "inr"},
                 {"plan_id": "team", "seats": 10, "currency": "inr"}):
        assert (await client.post("/billing/checkout", json={**body, "method": "upi"})).status_code == 400
    assert len(sent) == opened
    assert (await buy(plan_id="mini"))["line_items"][0]["price_data"] | {} == {
        "currency": "usd", "unit_amount": 250, "recurring": {"interval": "month"}, "product_data": {"name": "Lumisk Mini"}}
    assert (await client.post("/billing/checkout", json={"plan_id": "mini", "currency": "eur"})).status_code == 422

    # Someone who already pays in rupees can't add a plan in dollars.
    await stripe_event(client, "customer.subscription.created", {
        "id": "sub_inr", "customer": "cus_inr", "status": "active", "metadata": {"user_id": user["id"], "plan_id": "mini"}})
    async with SessionLocal() as session:
        (await session.get(User, user["id"])).stripe_customer_id = "cus_inr"
        await session.commit()
    r = await client.post("/billing/checkout", json={"plan_id": "pro", "currency": "usd"})
    assert r.status_code == 409 and "rupees" in r.json()["error"]["message"]
    await buy(plan_id="pro", currency="inr")

    offer = (await client.get("/billing/plans")).json()
    assert offer["upi"] is True and offer["stripe_test"] is True  # test accounts can always practise UPI
    override("stripe_secret_key", "sk_live_x")
    billing._upi.update(on=False, checked=-1e9)
    assert (await client.get("/billing/plans")).json()["upi"] is False  # looks it up in the background
    await asyncio.sleep(0.05)
    assert (await client.get("/billing/plans")).json()["upi"] is True
    billing._upi.update(on=False, checked=-1e9)


async def test_a_disputed_payment_tells_the_owner(client, monkeypatch):
    sent: list[str] = []

    async def fake_alert(title: str, body: str, http=None) -> None:
        sent.append(title)

    monkeypatch.setattr(billing.alerts, "send_alert", fake_alert)
    await stripe_event(client, "charge.dispute.created", {"id": "dp_1", "charge": "ch_1"})
    await asyncio.sleep(0)
    assert sent == ["A customer disputed a payment"]


async def test_refund_never_takes_the_balance_below_zero(client):
    user = await signup(client, "spent-it@example.com")
    meta = {"user_id": user["id"], "topup_id": "topup_500", "credits": 500}
    await stripe_event(client, "checkout.session.completed", {
        "id": "cs_pack2", "mode": "payment", "payment_status": "paid", "client_reference_id": user["id"], "metadata": meta})
    async with SessionLocal() as session:
        await credits.debit(session, user["id"], 540, "test")
        await session.commit()
    await stripe_event(client, "charge.refunded", {"id": "ch_pack2", "amount": 500, "amount_refunded": 500, "metadata": meta})
    assert (await me(client))["credits"] == 0


async def test_test_mode_checkout_upgrade_and_cancel(client):
    await signup(client, "testmode@example.com")
    r = await client.post("/billing/checkout", json={"plan_id": "pro"})
    assert r.status_code == 200 and r.json()["test_mode"] is True
    assert (await me(client))["plan_id"] == "pro"
    await client.post("/billing/checkout", json={"plan_id": "ultra"})
    account = await me(client)
    assert account["plan_id"] == "ultra" and account["subscription"]["plan_id"] == "ultra"
    assert (await client.post("/billing/cancel")).status_code == 200
    assert (await me(client))["plan_id"] == "free"


# ------------------------------------------------------------------ failover
async def test_rejected_key_fails_over_without_an_error_in_auto(client, fresh_health):
    await signup(client, "failover@example.com")
    ask = {"message": "Say hello in French"}
    first = parse_sse((await client.post("/chat", json=ask)).text)
    top = next(d for n, d in first if n == "done")["meta"]["model"]  # Auto's first choice for this request
    provider = registry.models[top["id"]].provider_id
    registry.mock_runtime.rejected_key[provider] = True
    try:
        r = await client.post("/chat", json=ask)
    finally:
        registry.mock_runtime.rejected_key.pop(provider, None)
    events = parse_sse(r.text)
    names = [n for n, _ in events]
    assert "error" not in names and names[-1] == "done"
    fallback = next(d for n, d in events if n == "fallback")
    assert fallback["from"]["id"] == top["id"] and "key" in fallback["reason"]
    done = next(d for n, d in events if n == "done")
    assert registry.models[done["meta"]["model"]["id"]].provider_id != provider


async def test_picked_model_answers_alone_even_when_it_fails(client, fresh_health):
    """A model the user picked never hands the request to another model: it says what went wrong instead."""
    await signup(client, "picked-only@example.com")
    pinned = next(m for m in registry.available_models() if m.provider_id == "sim-a" and "text" in m.capabilities)
    registry.mock_runtime.rejected_key["sim-a"] = True
    try:
        r = await client.post("/chat", json={"message": "Say hello in French", "model": pinned.id})
    finally:
        registry.mock_runtime.rejected_key.pop("sim-a", None)
    events = parse_sse(r.text)
    names = [n for n, _ in events]
    assert names[-1] == "error" and "fallback" not in names
    assert {d["model"]["id"] for n, d in events if n == "model_selected"} == {pinned.id}
    error = next(d for n, d in events if n == "error")
    assert error["code"] == "model_failed" and error["pick_auto"] is True
    assert pinned.display_name in error["message"] and "Auto" in error["message"]
    assert "offline" not in error["message"].lower()
    assert (await me(client))["credits"] == 50  # nothing charged


async def test_picked_model_gets_a_second_try_after_a_passing_outage(client, fresh_health, monkeypatch):
    await signup(client, "picked-retry@example.com")
    pinned = next(m for m in registry.available_models() if m.provider_id == "sim-a" and "text" in m.capabilities)
    adapter = registry.adapters["sim-a"]
    original, calls = adapter.generate, []

    async def flaky(model, req, api_key):
        calls.append(model.id)
        if len(calls) == 1:
            raise ProviderError("server", "Simulated 502", status=502)
        async for chunk in original(model, req, api_key):
            yield chunk

    monkeypatch.setattr(adapter, "generate", flaky)
    r = await client.post("/chat", json={"message": "Say hello in French", "model": pinned.id})
    events = parse_sse(r.text)
    assert [n for n, _ in events][-1] == "done"
    assert calls == [pinned.id, pinned.id]  # the same model, twice; nobody else
    assert any(n == "thinking" and d.get("stage") == "retrying" for n, d in events)
    assert next(d for n, d in events if n == "done")["meta"]["model"]["id"] == pinned.id


async def test_picked_model_never_joins_a_team(client, fresh_health):
    await signup(client, "picked-team@example.com")
    pinned = next(m for m in registry.available_models() if m.provider_id == "sim-a" and "text" in m.capabilities)
    r = await client.post("/chat", json={"message": "Explain how DNS works step by step", "team": True, "model": pinned.id})
    events = parse_sse(r.text)
    meta = next(d for n, d in events if n == "done")["meta"]
    assert meta["strategy"] == "single" and meta["model"]["id"] == pinned.id
    assert {d["model"]["id"] for n, d in events if n == "model_selected"} == {pinned.id}
    assert any("Auto" in note for note in meta["notes"])


async def test_failed_job_refunds_reserved_credits(client, fresh_health):
    user = await signup(client, "unlucky@example.com")
    mocks = [p for p in registry.providers.values() if p.is_mock]
    for spec in mocks:
        registry.mock_runtime.outage[spec.id] = True
    try:
        r = await client.post("/chat", json={"message": "hello"})
    finally:
        for spec in mocks:
            registry.mock_runtime.outage.pop(spec.id, None)
    assert [n for n, _ in parse_sse(r.text)][-1] == "error"
    assert (await me(client))["credits"] == 50
    kinds = [e["kind"] for e in (await client.get("/billing/ledger")).json()["entries"]]
    assert "reserve" in kinds and "refund" in kinds
    async with SessionLocal() as session:
        assert await credits.balance_of(session, user["id"]) == 50


# ------------------------------------------------------------------ sandbox
async def test_terminal_needs_an_account_and_runs_in_a_sandbox(client):
    """/terminal is Agent mode now: guests are asked to sign up, and members' commands run in a sandbox
    (tests/test_agent.py), never on this server (the test below)."""
    client.cookies.clear()
    await client.post("/auth/guest")
    r = await client.post("/chat", json={"message": "/terminal cat /etc/passwd"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "signup_required"


def test_engine_never_runs_user_code():
    """No shell, no eval: nothing a user sends can run as code on the server."""
    banned = re.compile(r"\b(subprocess|os\.system|os\.popen|os\.exec\w*|eval\(|exec\(|pickle\.loads?|marshal\.loads|__import__\()")
    root = Path(engine_app.__file__).resolve().parent
    # One exception: local_link.py starts Lumisk Link (a fixed program, fixed arguments) for the owner's
    # one-click "connect this computer". Nothing a user sends reaches it; checked below.
    # Two: media_make.py hands frames it drew itself to ffmpeg (found with shutil.which, fixed arguments, raw pixels in,
    # an MP4 in a temporary folder out). No text, file or address from a user ever reaches the command; checked below.
    allowed = {"local_link.py", "media_make.py"}
    offenders = [f"{path.relative_to(root)}:{n}" for path in root.rglob("*.py") if path.name not in allowed
                 for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if banned.search(line)]
    assert offenders == []
    local = (root / "local_link.py").read_text(encoding="utf-8")
    assert local.count("subprocess.Popen(") == 1 and "shell=True" not in local and "eval(" not in local
    assert '[node_path() or "node", str(LINK_SCRIPT), *args]' in local
    assert '_spawn(["connect", code, "--server", server, "--name", name, "--ask", asked_by])' in local
    assert '_spawn(["start"])' in local and local.count("_spawn([") == 2
    media = (root / "engine" / "media_make.py").read_text(encoding="utf-8")
    assert media.count("subprocess.Popen(") == 1 and media.count("subprocess.") == 5  # Popen, PIPE, DEVNULL twice, TimeoutExpired: nothing else
    assert "shell=True" not in media and "eval(" not in media and "exec(" not in media and "os.system" not in media
    assert 'return shutil.which("ffmpeg")' in media
    assert 'cmd = [ffmpeg, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS),' in media
    assert '"-movflags", "+faststart", target]' in media and 'target = os.path.join(folder, "video.mp4")' in media
    assert 'sound_in, sound_out = ["-i", tune], ["-c:a", "aac", "-b:a", "96k", "-shortest"]' in media  # our own track only
    assert 'tune = os.path.join(folder, "music.wav")' in media and media.count('"-i"') == 2


def test_generated_sites_run_in_an_opaque_sandbox():
    source = (REPO / "src" / "components" / "chat" / "WebsiteArtifact.tsx").read_text(encoding="utf-8")
    flags = re.search(r'SANDBOX = "([^"]+)"', source).group(1).split()
    assert "allow-scripts" in flags
    assert "allow-same-origin" not in flags and "allow-top-navigation" not in flags
