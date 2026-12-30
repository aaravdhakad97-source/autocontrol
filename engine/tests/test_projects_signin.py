"""Projects (instructions + knowledge reach the model), the Library, answer styles, and passwordless sign-in."""
from __future__ import annotations

import json
import time

import pytest

from app.providers.registry import registry
from app.routes import signin


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.split("\n\n"):
        name = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            out.append((name, data))
    return out


async def signup(client, email: str) -> dict:
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery", "name": "P"})
    assert r.status_code == 200, r.text
    return r.json()


def spy_on_models(monkeypatch) -> list[tuple[str, str]]:
    """(system prompt, last user message) of every simulated model call."""
    seen: list[tuple[str, str]] = []
    for spec in [p for p in registry.providers.values() if p.is_mock]:
        adapter = registry.adapters[spec.id]

        async def spy(model, req, api_key, _original=adapter.generate):
            seen.append((req.system or "", str(req.messages[-1].get("content", "")) if req.messages else ""))
            async for chunk in _original(model, req, api_key):
                yield chunk

        monkeypatch.setattr(adapter, "generate", spy)
    return seen


# ------------------------------------------------------------------ projects
async def test_project_instructions_and_knowledge_reach_every_chat_in_it(client, monkeypatch, fresh_health):
    await signup(client, "projects@example.com")
    r = await client.post("/projects", json={"name": "Thesis", "description": "My MSc thesis",
                                             "instructions": "Always cite the chapter you use."})
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    doc = await client.post(f"/projects/{pid}/docs", json={"name": "chapter1.md", "content": "Chapter 1: the blue heron nests in May."})
    assert doc.status_code == 200 and doc.json()["doc"]["size"] > 0
    seen = spy_on_models(monkeypatch)
    chat = await client.post("/chat", json={"message": "When does the heron nest?", "project_id": pid, "style": "concise"})
    assert chat.status_code == 200, chat.text
    cid = next(d for n, d in parse_sse(chat.text) if n == "meta")["conversation_id"]
    assert any("Always cite the chapter you use." in system and "Answer style: concise" in system for system, _ in seen)
    assert any("<project_knowledge" in user and "blue heron nests in May" in user for _, user in seen)

    detail = (await client.get(f"/projects/{pid}")).json()
    assert [c["id"] for c in detail["conversations"]] == [cid] and detail["docs"][0]["name"] == "chapter1.md"
    listing = (await client.get("/projects")).json()["projects"]
    assert listing[0]["chats"] == 1 and listing[0]["docs"] == 1

    # A chat moves out of the project, and deleting the project keeps its chats.
    assert (await client.patch(f"/conversations/{cid}", json={"project_id": ""})).json()["conversation"]["project_id"] is None
    assert (await client.patch(f"/conversations/{cid}", json={"project_id": pid})).json()["conversation"]["project_id"] == pid
    assert (await client.delete(f"/projects/{pid}")).status_code == 200
    assert (await client.get(f"/conversations/{cid}")).json()["conversation"]["project_id"] is None


async def test_projects_are_private(client):
    await signup(client, "owner-p@example.com")
    pid = (await client.post("/projects", json={"name": "Mine"})).json()["project"]["id"]
    await signup(client, "other-p@example.com")
    assert (await client.get(f"/projects/{pid}")).status_code == 404
    assert (await client.post(f"/projects/{pid}/docs", json={"content": "x"})).status_code == 404
    assert (await client.post("/chat", json={"message": "hi", "project_id": pid})).status_code == 404
    assert (await client.get("/projects")).json()["projects"] == []


async def test_guests_cant_make_projects(client):
    client.cookies.clear()
    await client.post("/auth/guest")
    assert (await client.post("/projects", json={"name": "Nope"})).status_code in (401, 403)


async def test_library_lists_what_was_made(client, fresh_health):
    await signup(client, "library@example.com")
    r = await client.post("/chat", json={"message": "Build a landing page for a bike repair shop", "mode": "website"})
    assert r.status_code == 200
    items = (await client.get("/library")).json()["items"]
    assert any(i["kind"] == "website" for i in items)
    assert all(i["kind"] == "website" for i in (await client.get("/library", params={"kind": "website"})).json()["items"])


# ------------------------------------------------------------------ sign-in
def test_next_paths_never_leave_the_site():
    assert signin.safe_next("/projects/abc") == "/projects/abc"
    for bad in ("https://evil.example", "//evil.example", "/\\evil", None, ""):
        assert signin.safe_next(bad) == "/chat"


async def test_google_button_is_off_without_keys(client, monkeypatch):
    monkeypatch.setattr(signin, "live_env", lambda name: "")
    assert (await client.get("/auth/providers")).json()["google"] is False
    r = await client.get("/auth/google/start", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login?error=google_off"


async def test_google_start_redirects_with_a_signed_state(client, monkeypatch):
    monkeypatch.setattr(signin, "live_env", lambda name: {"GOOGLE_CLIENT_ID": "cid-test", "GOOGLE_CLIENT_SECRET": "s"}.get(name, ""))
    r = await client.get("/auth/google/start", params={"next": "/projects"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith(signin.GOOGLE_AUTH)
    assert "client_id=cid-test" in r.headers["location"] and signin.STATE_COOKIE in r.headers.get("set-cookie", "")
    # A callback whose state doesn't match the cookie signs nobody in.
    bad = await client.get("/auth/google/callback", params={"code": "x", "state": "not-the-state"}, follow_redirects=False)
    assert bad.status_code == 302 and bad.headers["location"] == "/login?error=google_failed"


async def test_email_link_signs_in_once(client):
    client.cookies.clear()
    r = await client.post("/auth/email-link", json={"email": "Linked@Example.com", "next": "/projects"})
    assert r.status_code == 200, r.text
    url = r.json()["dev_url"]  # development without an email service shows the link
    token = url.split("token=", 1)[1]
    client.cookies.clear()
    ok = await client.post("/auth/email-link/verify", json={"token": token})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["next"] == "/projects" and body["user"]["email"] == "linked@example.com" and not body["user"]["is_guest"]
    assert (await client.get("/auth/me")).json()["user"]["email"] == "linked@example.com"
    again = await client.post("/auth/email-link/verify", json={"token": token})
    assert again.status_code == 400 and again.json()["error"]["code"] == "used_link"


async def test_email_links_expire_and_cant_be_forged(client):
    old = signin.make_link_token("late@example.com", "/chat", now=time.time() - 3_600)
    r = await client.post("/auth/email-link/verify", json={"token": old})
    assert r.json()["error"]["code"] == "expired_link"
    forged = signin.make_link_token("victim@example.com", "/chat")[:-4] + "abcd"
    assert (await client.post("/auth/email-link/verify", json={"token": forged})).json()["error"]["code"] == "invalid_link"


@pytest.mark.parametrize("style", ["shouty", "<script>"])
async def test_unknown_styles_are_refused(client, style):
    await signup(client, f"style-{abs(hash(style))}@example.com")
    assert (await client.post("/chat", json={"message": "hi", "style": style})).status_code == 422
