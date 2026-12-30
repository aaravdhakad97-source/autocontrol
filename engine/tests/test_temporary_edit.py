"""Temporary chats, editing the last message, and the sign-in peek the front page uses."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import update

from app.db import SessionLocal
from app.models import Conversation, utcnow
from app.routes.conversations import delete_old_temporary
from test_projects_signin import parse_sse, signup, spy_on_models


def started(response) -> str:
    assert response.status_code == 200, response.text
    return next(data for name, data in parse_sse(response.text) if name == "meta")["conversation_id"]


async def test_temporary_chat_stays_out_of_lists_and_cannot_be_shared(client, fresh_health):
    await signup(client, "temporary@example.com")
    kept = started(await client.post("/chat", json={"message": "Tell me about otters"}))
    hidden = started(await client.post("/chat", json={"message": "Tell me about badgers", "temporary": True}))
    for path in ("/conversations", "/conversations?q=badgers"):
        ids = [c["id"] for c in (await client.get(path)).json()["conversations"]]
        assert hidden not in ids
    assert kept in [c["id"] for c in (await client.get("/conversations")).json()["conversations"]]
    # It still works as a chat: a second message continues it, and it can't be shared.
    assert started(await client.post("/chat", json={"message": "And their diet?", "conversation_id": hidden})) == hidden
    assert (await client.post(f"/conversations/{hidden}/share")).status_code == 400
    assert (await client.delete(f"/conversations/{hidden}")).status_code == 200
    assert (await client.get(f"/conversations/{hidden}")).status_code == 404


async def test_old_temporary_chats_are_deleted_and_others_are_not(client, fresh_health):
    await signup(client, "cleanup@example.com")
    kept = started(await client.post("/chat", json={"message": "Keep this one"}))
    old = started(await client.post("/chat", json={"message": "Old temporary", "temporary": True}))
    new = started(await client.post("/chat", json={"message": "New temporary", "temporary": True}))
    async with SessionLocal() as session:
        await session.execute(update(Conversation).where(Conversation.id.in_([kept, old]))
                              .values(updated_at=utcnow() - timedelta(hours=30)))
        await session.commit()
        assert await delete_old_temporary(session) == 1
    assert (await client.get(f"/conversations/{old}")).status_code == 404
    assert (await client.get(f"/conversations/{new}")).status_code == 200
    assert (await client.get(f"/conversations/{kept}")).status_code == 200


async def test_editing_the_last_message_replaces_it_and_its_answer(client, monkeypatch, fresh_health):
    await signup(client, "edit@example.com")
    conv = started(await client.post("/chat", json={"message": "Tell me about cats"}))
    seen = spy_on_models(monkeypatch)
    started(await client.post("/chat", json={"message": "Tell me about walruses", "conversation_id": conv,
                                             "regenerate": True, "edit": True}))
    assert any("walruses" in last for _, last in seen) and not any("cats" in last for _, last in seen)
    messages = (await client.get(f"/conversations/{conv}")).json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "Tell me about walruses"
    # Without `edit`, the words sent with a regenerate are ignored, as before.
    started(await client.post("/chat", json={"message": "something else", "conversation_id": conv, "regenerate": True}))
    messages = (await client.get(f"/conversations/{conv}")).json()["messages"]
    assert messages[0]["content"] == "Tell me about walruses"


async def test_peek_says_member_only_for_accounts(client):
    client.cookies.clear()
    assert (await client.get("/auth/peek")).json() == {"member": False}
    await client.post("/auth/guest")
    assert (await client.get("/auth/peek")).json() == {"member": False}
    await signup(client, "peek@example.com")
    assert (await client.get("/auth/peek")).json() == {"member": True}