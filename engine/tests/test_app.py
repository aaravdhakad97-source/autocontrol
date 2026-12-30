"""The Lumisk app (hey Lumisk): what a paired computer's own key may do, asking before risky things, and transcription failover."""
from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest

from app.devices_hub import hub
from app.engine.classifier import wants_action
from app.providers.base import ProviderSpec
from app.providers.keys import KeyPool
from app.providers.registry import registry
from app.routes import voice

WAV = b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 4_000


async def paired_app(client, email, full_access=True):
    """Sign up, pair a computer, sign out again. Returns the headers the app sends."""
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery", "name": "Asha Rao"})
    assert r.status_code == 200, r.text
    me = (await client.get("/auth/me")).json()["user"]
    code = hub.new_code(me["id"], full_access=full_access)
    paired = (await client.post("/devices/pair", json={"code": code, "name": "Laptop", "report": {
        "full_access": full_access, "folders": ["C:\\Users\\asha"], "abilities": {"files": True, "terminal": True, "control": True}}})).json()
    client.cookies.clear()
    return {"X-Device-Token": paired["token"]}, me["id"], paired["device_id"]


async def test_the_app_chats_with_its_own_key_but_cannot_open_the_account(client):
    headers, _, _ = await paired_app(client, "app-key@example.com")
    me = (await client.get("/devices/link/me", headers=headers)).json()
    assert me["name"] == "Asha" and me["device"] == "Laptop" and me["full_access"] is True
    r = await client.post("/chat", headers=headers, json={"message": "What is two plus two?", "voice": True, "hands_free": True})
    assert r.status_code == 200 and "event: done" in r.text and '"guest":false' in r.text
    for method, path in (("GET", "/conversations"), ("GET", "/auth/export"), ("GET", "/devices"), ("POST", "/devices/pair-code"),
                         ("POST", "/auth/delete-account")):
        r = await client.request(method, path, headers=headers, json={} if method == "POST" else None)
        assert r.status_code in (401, 422), f"{path} let a device key in: {r.status_code}"


async def test_a_wrong_or_removed_key_is_refused_instead_of_becoming_a_guest(client):
    r = await client.post("/chat", headers={"X-Device-Token": "x" * 40}, json={"message": "hello"})
    assert r.status_code == 401 and "set-cookie" not in r.headers


async def run_spoken(action, attrs, body, *, hands_free, answer, conversation="c-voice"):
    """One action asked for by voice on a computer with full access. Returns (what it said, was the user asked?)."""
    from types import SimpleNamespace

    from app.agent.pc import run_pc
    from app.agent.protocol import ToolCall
    from app.engine.events import Emitter

    live = hub.seen("dev-voice", "u-voice", "Laptop", "windows", {"abilities": {"files": True, "terminal": True, "control": True}, "full_access": True}, True)
    ctx = SimpleNamespace(user_id="u-voice", conversation_id=conversation, hands_free=hands_free, tools_used=[], remaining=lambda: 60.0)
    em = Emitter()

    async def person_and_computer():
        while True:
            await asyncio.sleep(0.01)
            for approval_id in list(hub.approvals):
                hub.answer("u-voice", approval_id, answer, for_chat=action != "delete")
            if not live.queue.empty():
                hub.finish("dev-voice", live.queue.get_nowait()["id"], {"ok": True, "output": "ok"})

    helper = asyncio.create_task(person_and_computer())
    try:
        shown, _, _ = await run_pc(ToolCall(tool="pc", arg=action, attrs=attrs, body=body), ctx, em, "t1")
    finally:
        helper.cancel()
        hub.forget("dev-voice")
    asked = any(em.queue.get_nowait()[0] == "approval" for _ in range(em.queue.qsize()))
    return shown, asked


async def test_by_voice_deleting_and_running_commands_ask_even_with_full_access():
    shown, asked = await run_spoken("delete", {"path": "C:\\Users\\asha\\old"}, "", hands_free=True, answer=False)
    assert asked and shown["ok"] is False
    shown, asked = await run_spoken("mkdir", {"path": "C:\\Users\\asha\\new"}, "", hands_free=True, answer=False)
    assert not asked and shown["ok"] is True  # harmless things just happen
    shown, asked = await run_spoken("delete", {"path": "C:\\Users\\asha\\old"}, "", hands_free=False, answer=False)
    assert not asked and shown["ok"] is True  # typed in the website with full access: as before
    try:
        _, first = await run_spoken("run", {}, "dir", hands_free=True, answer=True)
        _, again = await run_spoken("run", {}, "dir", hands_free=True, answer=True)
        assert first and not again  # one yes to commands covers the conversation
    finally:
        hub.allowed.clear()


@pytest.mark.parametrize("text,does", [
    ("send Riya a WhatsApp message saying I'm late", True), ("can you click the blue button", True), ("please rename that file to budget", True),
    ("what's written on my screen", True), ("what is the capital of France", False), ("how do I open a bank account", False),
    ("tell me a joke", False), ("why did the message fail in Python", False)])
def test_spoken_instructions_are_told_from_questions(text, does):
    assert wants_action(text) is does


async def test_transcription_moves_on_to_the_next_provider(client, monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if "groq" in request.url.host:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        assert request.url.path.endswith("/ai/run/@cf/openai/whisper-large-v3-turbo")
        return httpx.Response(200, json={"result": {"text": " Open Claude and type hi "}, "success": True})

    keys = KeyPool()
    keys.set_keys("groq", [("k1", "GROQ_API_KEY", "sk-one", "env")])
    keys.set_keys("cloudflare", [("k2", "CLOUDFLARE_API_TOKEN", "sk-two", "env")])
    providers = {
        "groq": ProviderSpec(id="groq", name="Groq", kind="openai_compat", base_url="https://api.groq.com/openai/v1"),
        "cloudflare": ProviderSpec(id="cloudflare", name="Cloudflare", kind="openai_compat",
                                   base_url="https://api.cloudflare.com/client/v4/accounts/abc/ai/v1")}
    headers, _, _ = await paired_app(client, "app-failover@example.com")
    monkeypatch.setattr(registry, "providers", providers)
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(registry, "http", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    r = await client.post("/voice/transcribe", headers=headers, files={"audio": ("speech.wav", WAV, "audio/wav")},
                          data={"language": "en", "hint": "Lumisk, Claude"})
    assert r.status_code == 200 and r.json() == {"text": "Open Claude and type hi", "provider": "cloudflare"}
    sent = json.loads(calls[-1].content)
    assert base64.b64decode(sent["audio"]) == WAV and sent["language"] == "en" and "Lumisk" in sent["initial_prompt"]


def test_gemini_transcription_uses_a_chat_message_and_reads_the_reply():
    req = voice._stt_request("google", "https://g.example/v1beta/openai", "k", WAV, ("audio/wav", "wav"), "en", "Lumisk")
    assert req["url"].endswith("/chat/completions") and req["json"]["messages"][0]["content"][1]["input_audio"]["format"] == "wav"
    assert voice._stt_text("google", {"choices": [{"message": {"content": " hello "}}]}) == "hello"


async def test_the_app_and_demo_accounts_never_open_the_allow_window(client, monkeypatch, override, no_real_link):
    from types import SimpleNamespace

    from app import connect_here, local_link

    override("app_env", "development")
    monkeypatch.setattr(local_link, "node_path", lambda: "node")
    headers, _, _ = await paired_app(client, "no-window@example.com")
    r = await client.post("/chat", headers=headers, json={"message": "click the start button on my screen", "hands_free": True})
    assert r.status_code == 200 and "event: done" in r.text and "computer_ask" not in r.text
    assert no_real_link == []  # only the signed-in website may ask to connect a computer
    # Allowed before, but its Link doesn't come back: still no window.
    async def yes(*_):
        return True

    async def never(*_, **__):
        return "timeout"

    monkeypatch.setattr(connect_here, "allowed_before", yes)
    monkeypatch.setattr(connect_here, "try_resume", lambda _: True)
    monkeypatch.setattr(connect_here, "wait", never)
    r = await client.post("/chat", headers=headers, json={"message": "click the start button on my screen", "hands_free": True})
    assert r.status_code == 200 and "event: done" in r.text and "computer_ask" not in r.text
    assert no_real_link == []
    # The demo password is in the code, so whoever knows it must not be able to get a real computer.
    assert "Demo accounts" in connect_here.problem(SimpleNamespace(is_guest=False, email="User@Demo.test"))
    assert connect_here.problem(SimpleNamespace(is_guest=False, email="asha@example.com")) is None


def test_a_cleared_key_is_not_a_saved_connection(tmp_path, monkeypatch):
    from app import connect_here

    monkeypatch.setenv("LUMISK_LINK_DIR", str(tmp_path))
    assert connect_here.saved_link() is False
    for token, saved in (("", False), ({"dpapi": "abc"}, True)):
        (tmp_path / "config.json").write_text(json.dumps({"token": token}), encoding="utf-8")
        assert connect_here.saved_link() is saved


async def test_one_allow_is_enough_while_link_is_still_starting(client, monkeypatch, override, no_real_link):
    from app import connect_here, local_link

    override("app_env", "development")
    monkeypatch.setattr(local_link, "node_path", lambda: "node")
    await client.post("/auth/signup", json={"email": "one-allow@example.com", "password": "correct horse battery", "name": "Asha"})
    user_id = (await client.get("/auth/me")).json()["user"]["id"]
    assert (await client.post("/devices/connect-here", json={})).json()["status"] == "asking"
    paired = await client.post("/devices/pair", json={"code": no_real_link[-1][0], "name": connect_here.computer_name()})
    # Paired, but a slow computer hasn't started Link yet: Lumisk waits instead of opening a second window.
    assert (await client.post("/devices/connect-here", json={"auto": True})).json()["status"] == "starting"
    connect_here.begin_for(user_id, "one-allow@example.com")
    assert len(no_real_link) == 1
    await client.get("/devices/link/poll?wait=0", headers={"x-device-token": paired.json()["token"]})
    assert (await client.post("/devices/connect-here", json={})).json()["status"] == "connected"
    # If Link never comes, pressing Connect again does ask.
    hub.forget(paired.json()["device_id"])
    connect_here._finishing[user_id] = connect_here.time.monotonic() - connect_here.FINISH_WAIT_S - 1
    monkeypatch.setattr(connect_here, "saved_link", lambda: False)
    assert (await client.post("/devices/connect-here", json={})).json()["status"] == "asking"

async def test_live_words_are_free_and_only_for_the_app(client, monkeypatch):
    async def transcript(*_, **__):
        return httpx.Response(200, json={"result": {"text": "Open Cla"}, "success": True})

    keys = KeyPool()
    keys.set_keys("cloudflare", [("k2", "CLOUDFLARE_API_TOKEN", "sk-two", "env")])
    headers, _, _ = await paired_app(client, "app-live@example.com")
    monkeypatch.setattr(registry, "providers", {"cloudflare": ProviderSpec(
        id="cloudflare", name="Cloudflare", kind="openai_compat", base_url="https://api.cloudflare.com/client/v4/accounts/abc/ai/v1")})
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(registry, "http", httpx.AsyncClient(transport=httpx.MockTransport(transcript)))
    charged: list[str] = []

    async def debit(_session, user_id, *_, **__):
        charged.append(user_id)

    monkeypatch.setattr(voice.credits, "debit", debit)
    audio = {"audio": ("speech.wav", WAV, "audio/wav")}
    r = await client.post("/voice/transcribe?live=1", headers=headers, files=audio)
    assert r.status_code == 200 and r.json()["text"] == "Open Cla" and charged == []
    assert (await client.post("/voice/transcribe", headers=headers, files=audio)).status_code == 200 and len(charged) == 1
    # Longer recordings aren't "live words", and a signed-in browser pays as usual.
    long = {"audio": ("speech.wav", WAV + b"\x00" * voice.LIVE_MAX_BYTES, "audio/wav")}
    assert (await client.post("/voice/transcribe?live=1", headers=headers, files=long)).status_code == 200 and len(charged) == 2
    await client.post("/auth/login", json={"email": "app-live@example.com", "password": "correct horse battery"})
    assert (await client.post("/voice/transcribe?live=1", files=audio)).status_code == 200 and len(charged) == 3


async def test_the_app_can_show_what_it_sees_and_the_picture_is_deleted_soon(client):
    import io
    from datetime import timedelta

    from PIL import Image
    from sqlalchemy import update

    from app import uploads
    from app.db import SessionLocal
    from app.models import Upload, utcnow
    from app.routes.files import delete_app_pictures

    headers, user_id, _ = await paired_app(client, "app-eyes@example.com")
    picture = io.BytesIO()
    Image.new("RGB", (320, 200), "white").save(picture, "JPEG")
    r = await client.post("/files", headers=headers, files={"file": ("screen.jpg", picture.getvalue(), "image/jpeg")})
    assert r.status_code == 200, r.text
    seen = r.json()["file"]
    assert seen["kind"] == "image"
    r = await client.post("/files", headers=headers, files={"file": ("notes.txt", b"private notes", "text/plain")})
    assert r.status_code == 415
    for method, path in (("GET", "/files"), ("GET", f"/files/{seen['id']}/content"), ("DELETE", f"/files/{seen['id']}")):
        assert (await client.request(method, path, headers=headers)).status_code == 401  # it can send, not look around
    async with SessionLocal() as session:
        assert await delete_app_pictures(session) == 0  # still there for a follow-up question
        path = uploads.stored_path(user_id, seen["id"], (await session.get(Upload, seen["id"])).ext)
        assert path.exists()
        await session.execute(update(Upload).where(Upload.id == seen["id"]).values(created_at=utcnow() - timedelta(hours=2)))
        await session.commit()
        assert await delete_app_pictures(session) == 1 and not path.exists()
    await client.post("/auth/login", json={"email": "app-eyes@example.com", "password": "correct horse battery"})
    r = await client.post("/files", files={"file": ("mine.jpg", picture.getvalue(), "image/jpeg")})
    async with SessionLocal() as session:  # files the user chose stay
        await session.execute(update(Upload).where(Upload.id == r.json()["file"]["id"]).values(created_at=utcnow() - timedelta(days=9)))
        await session.commit()
        assert await delete_app_pictures(session) == 0


async def test_hearing_goes_on_when_one_geminis_free_limit_is_used_up(client, monkeypatch):
    """Google counts limits per model: the spare one takes over, and the key stays in use for everything else."""
    import httpx

    from app.engine.router import KEPT_FOR_HEARING
    from app.providers.keys import KeyPool
    from app.providers.registry import registry

    assert f"google/{voice.STT_MODELS['google']}" in KEPT_FOR_HEARING
    keys = KeyPool()
    keys.set_keys("google", [("g1", "g", "secret-g", "env")])
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(voice, "_backends", lambda kind: [("google", "https://g.example/v1beta/openai")])
    asked = []

    class Http:
        async def post(self, url, **kw):
            asked.append(kw["json"]["model"])
            if spare_works and len(asked) == 2:
                return httpx.Response(200, json={"choices": [{"message": {"content": "hey Lumisk"}}]})
            return httpx.Response(429, json={"error": {"message": "You exceeded your current quota, please check your plan and billing details"}})

    monkeypatch.setattr(registry, "http", Http())
    await client.post("/auth/signup", json={"email": "app-spare@example.com", "password": "correct horse battery", "accept_terms": True})
    spare_works = True
    audio = {"audio": ("a.wav", WAV + b"\0" * 1000, "audio/wav")}
    r = await client.post("/voice/transcribe", files=audio)
    assert r.status_code == 200 and r.json()["text"] == "hey Lumisk"
    assert asked == [voice.STT_MODELS["google"], voice.STT_SPARE["google"]]
    spare_works = False
    assert (await client.post("/voice/transcribe", files=audio)).status_code >= 400
    assert keys.has_usable("google")
