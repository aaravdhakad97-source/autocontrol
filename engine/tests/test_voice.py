"""Voice: capabilities, transcription and speech through a faked OpenAI, credits, limits, and voice chat turns."""
from __future__ import annotations

import json

import httpx
import pytest

from app.providers.base import ProviderSpec
from app.providers.keys import KeyPool
from app.providers.registry import registry
from app.routes import voice

WEBM = b"\x1aE\xdf\xa3" + b"\x00" * 2_000


async def signup(client, email):
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery", "name": "V"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def fake_openai(monkeypatch):
    """An 'openai' provider with one key, and an HTTP client that answers like OpenAI's audio API."""
    calls: list[httpx.Request] = []
    state = {"status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"error": {"message": "Incorrect API key provided"}})
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "hello from the microphone"})
        if request.url.path.endswith("/audio/speech"):
            return httpx.Response(200, content=b"ID3fake-mp3-bytes", headers={"content-type": "audio/mpeg"})
        return httpx.Response(404)

    spec = ProviderSpec(id="openai", name="OpenAI", kind="openai_compat", base_url="https://api.openai.com/v1")
    keys = KeyPool()
    keys.set_keys("openai", [("k1", "OPENAI_API_KEY", "sk-test", "env")])
    monkeypatch.setattr(registry, "providers", {**registry.providers, "openai": spec})
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(registry, "http", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return calls, state


@pytest.mark.parametrize("head,ext", [(b"\x1aE\xdf\xa3....", "webm"), (b"OggS....", "ogg"), (b"ID3\x04", "mp3"),
                                      (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"), (b"\x00\x00\x00\x20ftypM4A ", "m4a")])
def test_audio_is_recognised_by_content(head, ext):
    assert voice.sniff_audio(head)[1] == ext


def test_other_files_are_not_audio():
    assert voice.sniff_audio(b"%PDF-1.7") is None and voice.sniff_audio(b"\x89PNG\r\n") is None


async def test_capabilities_without_keys(client):
    await client.post("/auth/guest")
    caps = (await client.get("/voice/capabilities")).json()
    assert caps["stt"] is None and caps["tts"] is None and caps["server_voice"] is False


async def test_server_voice_is_for_members(client, fake_openai):
    await client.post("/auth/guest")
    r = await client.post("/voice/speak", json={"text": "hi"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "signup_required"


async def test_transcribe_and_speak_cost_one_credit_each(client, fake_openai):
    calls, _ = fake_openai
    me = await signup(client, "voice@example.com")
    start = me["user"]["credits"]
    caps = (await client.get("/voice/capabilities")).json()
    assert caps["stt"] == "openai" and caps["tts"] == "openai" and "alloy" in caps["voices"]

    r = await client.post("/voice/transcribe", files={"audio": ("clip.webm", WEBM, "audio/webm")}, data={"language": "en-US"})
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "hello from the microphone"
    sent = calls[-1]
    assert sent.headers["authorization"] == "Bearer sk-test" and b'name="model"' in sent.content and b"gpt-4o-mini-transcribe" in sent.content

    r = await client.post("/voice/speak", json={"text": "Hello there. " * 5, "voice": "nova"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
    assert json.loads(calls[-1].content)["voice"] == "nova"

    balance = (await client.get("/auth/me")).json()["user"]["credits"]
    assert balance == start - 2


async def test_non_audio_uploads_are_refused(client, fake_openai):
    await signup(client, "voice-pdf@example.com")
    r = await client.post("/voice/transcribe", files={"audio": ("x.webm", b"%PDF-1.7" + b"0" * 2_000, "audio/webm")})
    assert r.status_code == 415


async def test_a_rejected_key_is_parked_and_the_error_stays_generic(client, fake_openai):
    calls, state = fake_openai
    await signup(client, "voice-badkey@example.com")
    state["status"] = 401
    r = await client.post("/voice/speak", json={"text": "hello"})
    assert r.status_code == 502
    assert "sk-test" not in r.text and "Incorrect API key" not in r.text  # never leak provider details
    assert registry.keys.keys("openai")[0].status == "invalid"
    assert (await client.get("/voice/capabilities")).json()["tts"] is None  # no usable key left


async def test_voice_chat_turns_are_marked_and_answered_briefly(client):
    await signup(client, "voice-chat@example.com")
    r = await client.post("/chat", json={"message": "tell me about the moon", "voice": True})
    done = next(json.loads(line[6:]) for block in r.text.split("\n\n") if block.startswith("event: done")
                for line in block.splitlines() if line.startswith("data: "))
    messages = (await client.get(f"/conversations/{done['conversation_id']}")).json()["messages"]
    assert messages[0]["meta"].get("voice") is True
