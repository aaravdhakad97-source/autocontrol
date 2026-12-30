"""Custom OpenAI-compatible providers and the new catalog hosts.

Address rules, priors for models the engine has never heard of, and the admin flow against a fake
server: tested before anything is saved, the key encrypted and never shown, chat through it, removal.
"""
from __future__ import annotations

import ipaddress
import json

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import delete, select, update

from app import settings_store
from app.db import SessionLocal
from app.models import ProviderKey, User
from app.providers import custom, profiles
from app.providers.base import ProviderError, ProviderSpec
from app.providers.catalog import CLOUD_BY_ID, CLOUD_PROVIDERS
from app.providers.openai_compat import OpenAICompatAdapter
from app.providers.registry import registry

KEY = "sk-test-custom-0123456789"
WRONG_KEY = "sk-wrong-key-987654321"
PUBLIC_IP = ipaddress.ip_address("93.184.216.34")
ANSWER = "Hello from the custom server."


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


def done_of(events: list[tuple[str, dict]]) -> dict:
    return next(data for name, data in events if name == "done")


def fake_server(models: tuple[str, ...] = ("acme-chat-large", "my-finetune", "text-embedding-small", "flux-dev"), *,
                key: str | None = None, list_route: bool = True, reject_stream_options: bool = False):
    """A tiny OpenAI-compatible API. Returns (app, the chat request bodies it received)."""
    app = FastAPI()
    calls: list[dict] = []

    def refused(request: Request) -> JSONResponse | None:
        sent = request.headers.get("authorization", "")
        if key is None or sent == f"Bearer {key}":
            return None
        # Like some real APIs, repeat the key that was refused.
        return JSONResponse({"error": {"message": f"Incorrect API key provided: {sent.removeprefix('Bearer ')}"}},
                            status_code=401)

    if list_route:
        @app.get("/v1/models")
        async def list_models(request: Request):
            return refused(request) or {"object": "list", "data": [{"id": m, "object": "model"} for m in models]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        denied = refused(request)
        if denied is not None:
            return denied
        body = await request.json()
        calls.append(body)
        if reject_stream_options and "stream_options" in body:
            return JSONResponse({"error": {"message": "Unrecognized request argument supplied: stream_options"}},
                                status_code=400)

        async def events():
            for piece in ("Hello ", "from ", "the custom server."):
                yield f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n"
            yield f"data: {json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}]})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return app, calls


@pytest.fixture
async def serve(monkeypatch):
    """serve(app): every request the engine makes goes to `app` instead of the network.
    Afterwards, whatever custom provider the test added is removed again."""
    clients: list[httpx.AsyncClient] = []

    def use(app: FastAPI) -> None:
        fake = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), timeout=30)
        clients.append(fake)
        monkeypatch.setattr(registry, "http", fake)

    yield use
    if custom.records():
        await settings_store.set_value(custom.STORE_KEY, [])
        async with SessionLocal() as session:
            await session.execute(delete(ProviderKey).where(ProviderKey.provider_id.like(f"{custom.ID_PREFIX}%")))
            await session.commit()
        registry.load_custom()
        await registry.rebuild()
    for fake in clients:
        await fake.aclose()


@pytest.fixture
def public_dns(monkeypatch):
    async def resolve(host: str, port: int):
        return [PUBLIC_IP]

    monkeypatch.setattr(custom, "resolve", resolve)


async def signup(client, email: str, admin: bool = True) -> dict:
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery"})
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    async with SessionLocal() as session:
        await session.execute(update(User).where(User.id == user["id"]).values(is_admin=admin))
        await session.commit()
    return user


# ------------------------------------------------------------------ catalog
def test_new_hosts_are_in_the_catalog():
    ids = [p.id for p in CLOUD_PROVIDERS]
    assert len(ids) == len(set(ids))
    for pid in ("deepinfra", "sambanova", "nvidia", "huggingface", "hyperbolic", "moonshot", "qwen", "cohere",
                "zai", "minimax", "vercel", "requesty", "novita", "nebius", "siliconflow", "baseten", "chutes", "featherless"):
        spec = CLOUD_BY_ID[pid]
        assert spec.kind == "openai_compat" and spec.base_url.startswith("https://") and spec.env_keys, pid
        # New models from each host show up without a code change. Cohere's compatibility API has no
        # model list, so its models are written into the catalog instead.
        assert spec.discover is (pid != "cohere"), pid
    env_names = [name for p in CLOUD_PROVIDERS for name in p.env_keys]
    assert len(env_names) == len(set(env_names))  # one variable never feeds two providers
    assert profiles.match("zai-org/GLM-5.1") is not None and profiles.match("MiniMax-M3.1-Flash") is not None
    # A token made for downloading models must not start paying for inference on its own.
    assert "HF_TOKEN" not in CLOUD_BY_ID["huggingface"].env_keys
    assert CLOUD_BY_ID["cohere"].stream_usage is False


# ------------------------------------------------------------------ discovery priors
def test_open_instruct_models_count_as_chat_models():
    assert profiles.match("meta-llama/Llama-3.3-70B-Instruct") is not None
    assert profiles.match("Qwen/Qwen2.5-72B-Instruct") is not None
    assert profiles.match("gpt-3.5-turbo-instruct") is None  # completions-only
    assert profiles.match("nvidia/llama-3.1-nemotron-70b-reward") is None


def test_vision_comes_from_metadata_or_the_name():
    assert profiles.accepts_images("Qwen/Qwen2.5-VL-72B-Instruct")
    assert profiles.accepts_images("meta-llama/llama-4-maverick")
    assert not profiles.accepts_images("meta-llama/Llama-3.3-70B-Instruct")
    assert profiles.accepts_images("acme/new-model", {"architecture": {"input_modalities": ["text", "image"]}})
    assert not profiles.accepts_images("openai/gpt-4o", {"architecture": {"input_modalities": ["text"]}})
    assert profiles.accepts_images("acme/old-format", {"architecture": {"modality": "text+image->text"}})
    spec = ProviderSpec(id="openrouter", name="OpenRouter", kind="openai_compat", aggregator=True)
    name = "qwen/qwen2.5-vl-72b-instruct"
    assert "vision" in profiles.build_discovered(spec, {"id": name}, profiles.match(name)).capabilities


def test_priors_for_models_on_custom_servers():
    assert profiles.for_server("acme-chat-large", None, local=False)["q"] == 0.7
    assert profiles.for_server("black-forest-labs/FLUX.1-dev", None, local=False) is None
    assert profiles.for_server("acme-search", {"type": "embedding"}, local=False) is None
    assert profiles.for_server("painter-v2", {"architecture": {"output_modalities": ["image"]}}, local=False) is None
    hosted = profiles.for_server("qwen2.5-coder-7b-instruct", None, local=False)
    on_this_machine = profiles.for_server("qwen2.5-coder-7b-instruct", None, local=True)
    assert hosted["code"] == 0.88
    assert on_this_machine["q"] <= 0.67 and on_this_machine["code"] <= 0.71 and "tier" not in on_this_machine


# ------------------------------------------------------------------ address rules
async def test_base_url_rules(monkeypatch):
    names = {
        "llm.acme.test": [PUBLIC_IP],
        "intranet.acme.test": [ipaddress.ip_address("10.0.0.7")],
        "split.acme.test": [PUBLIC_IP, ipaddress.ip_address("192.168.0.2")],
    }

    async def resolve(host: str, port: int):
        return names.get(host, [])

    monkeypatch.setattr(custom, "resolve", resolve)
    check = custom.check_base_url
    assert await check("http://localhost:1234/v1/") == ("http://localhost:1234/v1", True)
    assert await check("http://127.0.0.1:8000/v1/chat/completions") == ("http://127.0.0.1:8000/v1", True)
    assert await check("http://[::1]:8080/v1/models") == ("http://[::1]:8080/v1", True)
    assert await check("https://LLM.acme.test/v1") == ("https://llm.acme.test/v1", False)
    assert await check("https://93.184.216.34:8443/openai/v1") == ("https://93.184.216.34:8443/openai/v1", False)
    for url, words in [
        ("llm.acme.test/v1", "https://"),
        ("ftp://llm.acme.test/v1", "https://"),
        ("http://llm.acme.test/v1", "https://"),  # plain http only for this machine
        ("https://intranet.acme.test/v1", "private network"),
        ("https://split.acme.test/v1", "private network"),  # every address must be public
        ("https://10.1.2.3/v1", "private network"),
        ("https://169.254.169.254/latest", "private network"),  # cloud metadata
        ("https://[fe80::1]/v1", "private network"),
        ("https://0.0.0.0/v1", "private network"),
        ("https://nowhere.acme.test/v1", "couldn't be found"),
        ("https://key:secret@llm.acme.test/v1", "key field"),
        ("https://llm.acme.test/v1?api_key=x", "base URL only"),
    ]:
        with pytest.raises(custom.CustomProviderError) as info:
            await check(url)
        assert words in str(info.value), url


def test_names_ids_and_typed_models():
    assert custom.clean_name("  My   GPU  box ") == "My GPU box"
    assert custom.new_id("My GPU box!", set()) == "custom-my-gpu-box"
    assert custom.new_id("My GPU box", {"custom-my-gpu-box"}) == "custom-my-gpu-box-2"
    assert custom.clean_models(["acme/model:7b", " acme/model:7b ", "", "other"]) == ["acme/model:7b", "other"]
    with pytest.raises(custom.CustomProviderError):
        custom.clean_models(["two words"])
    with pytest.raises(custom.CustomProviderError):
        custom.clean_name("x")


async def test_adapter_never_repeats_a_rejected_key():
    app, _ = fake_server(key=KEY)
    spec = ProviderSpec(id="custom-x", name="X", kind="openai_compat", base_url="http://localhost/v1")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
        with pytest.raises(ProviderError) as info:
            await OpenAICompatAdapter(spec, http).list_models(WRONG_KEY)
    assert info.value.kind == "auth" and WRONG_KEY not in info.value.message and "[key]" in info.value.message


# ------------------------------------------------------------------ admin flow
async def test_members_cannot_add_providers(client):
    await signup(client, "custom-member@example.com", admin=False)
    r = await client.post("/admin/custom-providers", json={"name": "Mine", "base_url": "http://localhost:1234/v1"})
    assert r.status_code == 403


async def test_server_on_this_machine_without_a_key(client, serve):
    app, calls = fake_server(models=("qwen2.5-coder-7b-instruct", "my-finetune", "text-embedding-small", "flux-dev"))
    serve(app)
    await signup(client, "custom-local@example.com")
    r = await client.post("/admin/custom-providers", json={"name": "Desk LM", "base_url": "http://localhost:1234/v1/"})
    assert r.status_code == 200, r.text
    view = r.json()["provider"]
    pid = view["id"]
    assert view["custom"] and view["is_local"] and view["base_url"] == "http://localhost:1234/v1"
    assert view["keys"] == [] and view["models"] == 2  # the embedding and image models are left out
    coder = registry.models[f"{pid}/qwen2.5-coder-7b-instruct"]
    assert coder.is_local and coder.price_out == 0 and coder.tier == "free" and "local" in coder.capabilities
    assert coder.q("code") < 0.8  # a 7B on this machine isn't scored like the hosted 480B coder

    r = await client.post("/chat", json={"message": "say hello", "model": f"{pid}/my-finetune"})
    assert r.status_code == 200, r.text
    done = done_of(parse_sse(r.text))
    assert ANSWER in done["content"] and done["meta"]["model"]["id"] == f"{pid}/my-finetune"
    assert calls and calls[0]["model"] == "my-finetune"

    assert (await client.delete(f"/admin/custom-providers/{pid}")).status_code == 200
    assert pid not in registry.providers and not any(m.startswith(f"{pid}/") for m in registry.models)
    assert (await client.delete(f"/admin/custom-providers/{pid}")).status_code == 404


async def test_remote_server_key_is_tested_encrypted_and_never_shown(client, serve, public_dns):
    app, calls = fake_server(key=KEY, reject_stream_options=True)
    serve(app)
    await signup(client, "custom-remote@example.com")
    body = {"name": "Acme AI", "base_url": "https://llm.acme.test/v1/chat/completions"}

    r = await client.post("/admin/custom-providers", json={**body, "key": WRONG_KEY})
    assert r.status_code == 400 and r.json()["error"]["message"] == "The server rejected the API key. Nothing was saved."
    assert WRONG_KEY not in r.text and custom.records() == []

    r = await client.post("/admin/custom-providers", json={**body, "key": KEY})
    assert r.status_code == 200, r.text
    view = r.json()["provider"]
    pid = view["id"]
    assert view["base_url"] == "https://llm.acme.test/v1" and not view["is_local"] and view["models"] == 2
    assert [k["masked"] for k in view["keys"]] == [f"{KEY[:4]}…{KEY[-4:]}"]
    listing = await client.get("/admin/providers")
    assert KEY not in r.text and KEY not in listing.text
    async with SessionLocal() as session:
        row = (await session.execute(select(ProviderKey).where(ProviderKey.provider_id == pid))).scalar_one()
    assert KEY not in row.key_encrypted and row.last4 == KEY[-4:]

    # This server refuses stream_options: the adapter stops sending it, retries, and the chat works.
    r = await client.post("/chat", json={"message": "say hello", "model": f"{pid}/acme-chat-large"})
    assert r.status_code == 200, r.text
    assert ANSWER in done_of(parse_sse(r.text))["content"]
    assert "stream_options" in calls[0] and "stream_options" not in calls[-1]
    assert registry.providers[pid].stream_usage is False

    again = await client.post("/admin/custom-providers", json={**body, "name": "Acme again", "key": KEY})
    assert again.status_code == 409  # the same server twice
    taken = await client.post("/admin/custom-providers", json={"name": "OpenAI", "base_url": "https://other.acme.test/v1"})
    assert taken.status_code == 409  # a catalog provider's name

    assert (await client.delete(f"/admin/custom-providers/{pid}")).status_code == 200
    async with SessionLocal() as session:
        assert (await session.execute(select(ProviderKey).where(ProviderKey.provider_id == pid))).first() is None


async def test_server_without_a_model_list_needs_typed_names(client, serve):
    app, _ = fake_server(list_route=False)
    serve(app)
    await signup(client, "custom-typed@example.com")
    url = "http://127.0.0.1:8080/v1"
    r = await client.post("/admin/custom-providers", json={"name": "Llama box", "base_url": url})
    assert r.status_code == 400 and "/models" in r.json()["error"]["message"] and custom.records() == []
    r = await client.post("/admin/custom-providers",
                          json={"name": "Llama box", "base_url": url, "models": ["llama-3.1-8b", "llama-3.1-8b"]})
    assert r.status_code == 200, r.text
    view = r.json()["provider"]
    assert view["models"] == 1 and view["models_available"] == 1


async def test_private_addresses_are_refused_by_the_api(client, serve):
    serve(fake_server()[0])
    await signup(client, "custom-ssrf@example.com")
    for url, words in [
        ("https://192.168.1.10/v1", "private network"),
        ("https://169.254.169.254/latest", "private network"),
        ("http://93.184.216.34/v1", "https://"),
        ("https://user:pw@93.184.216.34/v1", "key field"),
    ]:
        r = await client.post("/admin/custom-providers", json={"name": "Nope", "base_url": url})
        assert r.status_code == 400 and words in r.json()["error"]["message"], url
    assert custom.records() == []
