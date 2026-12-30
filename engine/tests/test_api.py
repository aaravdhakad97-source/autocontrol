"""End-to-end through the HTTP API with the simulated providers."""
from __future__ import annotations

import hashlib
import hmac
import json
import time

from app import credits
from app.db import SessionLocal
from app.routes.billing import verify_signature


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
    assert found, f"no done event: {[n for n, _ in events]} {[d for n, d in events if n == 'error']}"
    return found[0]


async def signup(client, email: str) -> dict:
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery"})
    assert r.status_code == 200, r.text
    return r.json()["user"]


async def test_guest_gets_three_free_tries(client):
    for left in (2, 1, 0):
        r = await client.post("/chat", json={"message": "hello there"})
        assert r.status_code == 200, r.text
        assert done_of(parse_sse(r.text))["trial_remaining"] == left
    r = await client.post("/chat", json={"message": "one more please"})
    assert r.status_code == 402
    assert r.json()["error"]["code"] == "trial_over"


async def test_signup_chat_charges_credits(client):
    user = await signup(client, "ada@example.com")
    assert user["credits"] == 50 and user["is_admin"] is True  # first account in dev becomes admin
    r = await client.post("/chat", json={"message": "Write a Python function that reverses a string"})
    events = parse_sse(r.text)
    names = [n for n, _ in events]
    assert names[0] == "meta" and names[-1] == "done"
    assert {"routing", "model_selected", "thinking", "token"} <= set(names)
    done = done_of(events)
    assert done["meta"]["intent"] == "code"
    assert done["credits_charged"] >= 2
    assert done["balance"] == 50 - done["credits_charged"]
    ledger = (await client.get("/billing/ledger")).json()["entries"]
    assert {"signup", "reserve"} <= {e["kind"] for e in ledger}

    convs = (await client.get("/conversations")).json()["conversations"]
    assert len(convs) == 1
    detail = (await client.get(f"/conversations/{convs[0]['id']}")).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]


async def test_website_build_then_edit_then_download(client):
    await signup(client, "builder@example.com")
    r = await client.post("/chat", json={"message": "Build a landing page for a coffee shop called Bean There", "mode": "website"})
    events = parse_sse(r.text)
    done = done_of(events)
    assert done["meta"]["strategy"] == "pipeline"
    assert done["meta"]["artifact"]["type"] == "website"
    finished = {d["id"] for n, d in events if n == "subtask" and d["status"] == "done"}
    assert {"plan", "copy", "design", "code"} <= finished
    assert "```html" in "".join(d["text"] for n, d in events if n == "token")

    conv = done["conversation_id"]
    r = await client.post("/chat", json={"message": "make it green", "conversation_id": conv})
    edit = done_of(parse_sse(r.text))
    assert edit["meta"]["strategy"] == "website_edit"
    assert edit["credits_charged"] < done["credits_charged"]  # an edit isn't billed as a second build

    z = await client.get(f"/conversations/{conv}/messages/{edit['message_id']}/site.zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"


async def test_team_mode_merges_drafts(client):
    await signup(client, "team@example.com")
    r = await client.post("/chat", json={"message": "Explain how vaccines train the immune system", "team": True})
    events = parse_sse(r.text)
    done = done_of(events)
    assert done["meta"]["strategy"] == "fusion"
    drafts = {d["id"] for n, d in events if n == "subtask" and d["role"] == "drafter" and d["status"] == "done"}
    assert len(drafts) >= 2


async def test_compare_mode_has_lanes(client):
    await signup(client, "compare@example.com")
    r = await client.post("/chat", json={"message": "/compare what is a closure in JavaScript?"})
    done = done_of(parse_sse(r.text))
    assert done["meta"]["strategy"] == "compare"
    assert len(done["meta"]["lanes"]) >= 2


async def test_image_generation(client):
    await signup(client, "artist@example.com")
    r = await client.post("/chat", json={"message": "Draw an image of a lighthouse at dusk"})
    events = parse_sse(r.text)
    image = next(d for n, d in events if n == "image")
    media = await client.get(image["url"].replace("/api/engine", ""))
    assert media.status_code == 200 and media.headers["content-type"].startswith("image/")


async def test_insufficient_credits_is_402(client):
    user = await signup(client, "broke@example.com")
    async with SessionLocal() as session:
        await credits.debit(session, user["id"], 45, "test")
        await session.commit()
    r = await client.post("/chat", json={"message": "Build a website for my gym", "mode": "website"})
    assert r.status_code == 402
    body = r.json()["error"]
    assert body["code"] == "insufficient_credits" and body["upgrade"] is True


async def test_route_preview_and_status(client):
    data = (await client.get("/engine/route-preview", params={"q": "write a rust function to parse json"})).json()
    assert data["classification"]["intent"] == "code" and data["picked"]
    status = (await client.get("/engine/status")).json()
    assert status["providers"] and status["mock_mode"] is True


def test_webhook_signature():
    payload = b'{"id":"evt_1"}'
    stamp = str(int(time.time()))
    sig = hmac.new(b"whsec_test", stamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
    assert verify_signature(payload, f"t={stamp},v1={sig}", "whsec_test")
    assert not verify_signature(payload, f"t={stamp},v1={'0' * 64}", "whsec_test")
    assert not verify_signature(payload, f"t={int(stamp) - 1000},v1={sig}", "whsec_test")


async def test_topup_webhook_is_idempotent(client):
    user = await signup(client, "payer@example.com")
    event = {"id": "evt_topup_1", "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_test_1", "mode": "payment", "payment_status": "paid", "client_reference_id": user["id"],
        "metadata": {"user_id": user["id"], "topup_id": "topup_500", "credits": 500}}}}
    payload = json.dumps(event).encode()
    for _ in range(2):
        stamp = str(int(time.time()))
        sig = hmac.new(b"whsec_test", stamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
        r = await client.post("/billing/webhook", content=payload, headers={"stripe-signature": f"t={stamp},v1={sig}"})
        assert r.status_code == 200
    me = (await client.get("/auth/me")).json()["user"]
    assert me["credits"] == 550
