"""No early give-ups without credit, and no lag from local models.

* An account out of credit still runs its host's free models (OpenRouter's ':free' ones), and a free
  model's rate limit doesn't stop the paid ones on the same key.
* Auto keeps models on this computer for the very end, and only loads one when the computer has the
  memory for it: a 3 GB model on a busy 8 GB laptop made every other request time out.
"""
from __future__ import annotations

import time

import pytest

from app.engine.events import Emitter
from app.engine.executor import AllModelsFailed, Executor
from app.engine.pipeline import failure_message
from app.engine.router import Candidate
from app.providers import ollama, profiles, sysmem
from app.providers.base import ModelSpec, ProviderError, ProviderSpec
from app.providers.catalog import CLOUD_BY_ID, q
from app.providers.keys import KeyPool
from app.providers.registry import registry

from test_failover import FakeAdapter, _ctx, _events, _req

GB = 1024**3


def _cand(model: ModelSpec, score: float = 1.0) -> Candidate:
    return Candidate(model, score, {}, {}, "chat", "medium", reason="test")


@pytest.fixture
def host(monkeypatch, fresh_health):
    """One cloud host with a paid and a free model on a single key (like OpenRouter)."""
    spec = ProviderSpec(id="po", name="Host O", kind="fake")
    paid = ModelSpec(id="po/paid", provider_id="po", api_name="paid", display_name="Paid model", quality=q(0.9),
                     price_in=1.0, price_out=2.0, ttft_ms=40)
    free = ModelSpec(id="po/free", provider_id="po", api_name="free:free", display_name="Free model", quality=q(0.8),
                     price_in=0.0, price_out=0.0, ttft_ms=40)
    spec.models = [paid, free]
    keys = KeyPool()
    keys.set_keys("po", [("ko1", "o-1", "secret-o-1", "env")])
    monkeypatch.setattr(registry, "providers", {"po": spec})
    monkeypatch.setattr(registry, "models", {paid.id: paid, free.id: free})
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(registry, "disabled_models", set())
    monkeypatch.setattr(registry, "unavailable", set())

    def build(script: list):
        adapter = FakeAdapter(spec, script)
        monkeypatch.setattr(registry, "adapters", {"po": adapter})
        return adapter, paid, free, keys

    return build


# ------------------------------------------------------------- free models without credit
def test_free_means_free_on_a_cloud_host_only():
    assert ModelSpec(id="a/b", provider_id="a", api_name="b", display_name="b", quality=q(0.5)).is_free
    assert not ModelSpec(id="a/b", provider_id="a", api_name="b", display_name="b", quality=q(0.5), price_out=0.1).is_free
    assert not ModelSpec(id="a/b", provider_id="a", api_name="b", display_name="b", quality=q(0.5), is_local=True).is_free
    assert not ModelSpec(id="a/b", provider_id="a", api_name="b", display_name="b", quality=q(0.5), is_mock=True).is_free


async def test_out_of_credit_still_runs_the_hosts_free_models(host):
    broke = ProviderError.from_status(402, "Insufficient credits. Add more using https://openrouter.ai/credits")
    adapter, paid, free, keys = host([broke, "ok"])
    ex = Executor(_ctx(), Emitter())
    result = await ex.run(_req(), [_cand(paid), _cand(free, 0.9)])
    assert result.model.id == "po/free"
    assert adapter.calls == [("po/paid", "secret-o-1"), ("po/free", "secret-o-1")]  # same key, no give-up
    key = keys.keys("po")[0]
    assert key.status == "active" and key.blocked("paid") and not key.blocked("free")
    # Until someone adds credit, only the free models are offered.
    assert [m.id for m in registry.available_models()] == ["po/free"]
    assert registry.provider_problem("po") == "is out of credit on its account"
    assert registry.provider_problem("po", free=True) is None
    assert registry.key_problems() == ["Host O is out of credit for paid models; its free models still work"]


async def test_a_free_models_rate_limit_leaves_the_paid_ones(host):
    adapter, paid, free, keys = host([ProviderError("rate_limit", "free-models-per-day", status=429, retry_after=60), "ok"])
    result = await Executor(_ctx(), Emitter()).run(_req(), [_cand(free), _cand(paid, 0.9)])
    assert result.model.id == "po/paid"
    key = keys.keys("po")[0]
    assert key.status == "active" and key.blocked("free") and not key.blocked("paid")


async def test_without_free_models_no_credit_still_parks_the_whole_key(host, monkeypatch):
    broke = ProviderError.from_status(402, "Insufficient credits")
    adapter, paid, free, keys = host([broke])
    monkeypatch.setattr(registry, "models", {paid.id: paid})
    with pytest.raises(AllModelsFailed):
        await Executor(_ctx(), Emitter()).run(_req(), [_cand(paid)])
    assert keys.keys("po")[0].status == "quota"


def test_a_paid_answer_lifts_the_paid_block_and_a_free_one_does_not():
    keys = KeyPool()
    keys.set_keys("po", [("ko1", "o-1", "secret-o-1", "env")])
    key = keys.keys("po")[0]
    keys.report_failure(key, ProviderError("payment", "no credit"), scope="paid")
    assert keys.acquire("po") is None and keys.acquire("po", free=True) is key
    keys.report_success(key, free=True)
    assert keys.acquire("po") is None  # a free answer proves nothing about credit
    keys.report_success(key)
    assert keys.acquire("po") is key


def test_openrouter_free_listings_are_priced_as_free():
    openrouter, other = CLOUD_BY_ID["openrouter"], CLOUD_BY_ID["novita"]
    profile = profiles.match("meta-llama/llama-3.3-70b-instruct")
    assert profile is not None
    free = profiles.build_discovered(openrouter, {"id": "meta-llama/llama-3.3-70b-instruct:free",
                                                  "pricing": {"prompt": "0", "completion": "0"}}, profile)
    assert free.is_free and free.price_out == 0
    paid = profiles.build_discovered(openrouter, {"id": "meta-llama/llama-3.3-70b-instruct",
                                                  "pricing": {"prompt": "0.0000001", "completion": "0.00000025"}}, profile)
    assert not paid.is_free and paid.price_out == pytest.approx(0.25)
    # Elsewhere a missing price is unknown, not free: the router stays conservative.
    unlisted = profiles.build_discovered(other, {"id": "meta-llama/llama-3.3-70b-instruct"}, profile)
    assert not unlisted.is_free and unlisted.price_out > 0
    variable = profiles.build_discovered(openrouter, {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
                                         profile)
    assert not variable.is_free


# --------------------------------------------------------------- local models: last, and only if they fit
@pytest.fixture
def mixed(monkeypatch, fresh_health):
    """Two cloud providers and a local model that the router ranked first."""
    specs = {pid: ProviderSpec(id=pid, name=f"Provider {pid}", kind="fake") for pid in ("pc", "pd")}
    local_spec = ProviderSpec(id="pl", name="Local", kind="fake", requires_key=False, is_local=True)
    cloud = [ModelSpec(id=f"{pid}/m", provider_id=pid, api_name="m", display_name=f"{pid.upper()} model", quality=q(0.8),
                       price_in=1.0, price_out=2.0, ttft_ms=40) for pid in specs]
    local = ModelSpec(id="pl/small", provider_id="pl", api_name="small", display_name="Small (local)", quality=q(0.6),
                      ttft_ms=40, is_local=True, params={"size_bytes": 3 * GB})
    keys = KeyPool()
    for pid in specs:
        keys.set_keys(pid, [(f"k-{pid}", pid, f"secret-{pid}", "env")])
    monkeypatch.setattr(registry, "providers", {**specs, "pl": local_spec})
    monkeypatch.setattr(registry, "models", {m.id: m for m in (*cloud, local)})
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(ollama, "_last_used", {})

    def build(script_c: list, script_d: list, script_l: list):
        adapters = {"pc": FakeAdapter(specs["pc"], script_c), "pd": FakeAdapter(specs["pd"], script_d),
                    "pl": FakeAdapter(local_spec, script_l)}
        monkeypatch.setattr(registry, "adapters", adapters)
        ranked = [_cand(local), _cand(cloud[0], 0.9), _cand(cloud[1], 0.8)]
        return adapters, ranked, local

    return build


async def test_auto_tries_every_cloud_model_before_the_local_one(mixed, monkeypatch):
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 16 * GB)
    adapters, ranked, local = mixed([ProviderError("server", "503", status=503)], [ProviderError("server", "503", status=503)],
                                    ["ok"])
    # The attempt budget is spent on the cloud models; the local one still gets its try at the end.
    result = await Executor(_ctx(), Emitter()).run(_req(), ranked, max_attempts=2, local_last_resort=True)
    assert result.model.id == "pl/small"
    assert [c[0] for a in ("pc", "pd", "pl") for c in adapters[a].calls] == ["pc/m", "pd/m", "pl/small"]


async def test_auto_leaves_a_local_model_alone_when_a_cloud_model_answers(mixed, monkeypatch):
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 16 * GB)
    adapters, ranked, local = mixed(["ok"], [], ["ok"])
    result = await Executor(_ctx(), Emitter()).run(_req(), ranked, max_attempts=6, local_last_resort=True)
    assert result.model.id == "pc/m"
    assert adapters["pl"].calls == []


async def test_a_local_model_that_does_not_fit_in_memory_is_not_loaded(mixed, monkeypatch):
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 2 * GB)  # a busy 8 GB laptop
    down = ProviderError("server", "503", status=503)  # and it stays down when it's asked once more
    adapters, ranked, local = mixed([down] * 5, [down] * 5, ["ok"])
    ctx = _ctx()
    em = Emitter()
    with pytest.raises(AllModelsFailed) as info:
        await Executor(ctx, em).run(_req(), ranked, max_attempts=6, local_last_resort=True)
    assert adapters["pl"].calls == []
    assert ctx.local_skipped == "Small (local)"
    steps = [data["text"] for event, data in _events(em) if event == "thinking" and data.get("stage") == "skipped"]
    assert steps and "low on free memory" in steps[0]
    code, message, retryable = failure_message(ctx, info.value)
    assert code == "all_failed" and "Small (local) wasn't loaded" in message and "offline" not in message.lower()


async def test_a_picked_local_model_runs_whatever_the_free_memory(mixed, monkeypatch):
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 1 * GB)
    adapters, ranked, local = mixed([], [], ["ok"])
    result = await Executor(_ctx(), Emitter()).run(_req(), [_cand(local)], exclusive=True)
    assert result.model.id == "pl/small"  # the user chose it


def test_fits_in_memory(monkeypatch, override):
    model = ModelSpec(id="pl/small", provider_id="pl", api_name="small", display_name="Small", quality=q(0.6),
                      is_local=True, params={"size_bytes": int(3.1 * GB)})
    monkeypatch.setattr(ollama, "_last_used", {})
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 2 * GB)
    assert not ollama.fits_in_memory(model)
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 6 * GB)
    assert ollama.fits_in_memory(model)
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 2 * GB)
    ollama._last_used[model.id] = time.monotonic()  # answered a minute ago: still loaded
    assert ollama.fits_in_memory(model)
    ollama._last_used.clear()
    monkeypatch.setattr(sysmem, "available_bytes", lambda: None)  # can't tell: don't block
    assert ollama.fits_in_memory(model)
    monkeypatch.setattr(sysmem, "available_bytes", lambda: 2 * GB)
    override("local_memory_guard", False)
    assert ollama.fits_in_memory(model)


def test_keep_alive_is_read_from_the_setting():
    assert ollama.keep_alive_seconds("5m") == 300
    assert ollama.keep_alive_seconds("90s") == 90
    assert ollama.keep_alive_seconds("1h") == 3600
    assert ollama.keep_alive_seconds("-1") == float("inf")
    assert ollama.keep_alive_seconds("soon") == 300


def test_free_memory_can_be_read_here():
    free = sysmem.available_bytes()
    assert free is None or free > 0


# ------------------------------------------------------------------ the request's own clock
async def test_running_out_of_request_time_says_so(host):
    adapter, paid, free, keys = host(["slow:5"])
    ctx = _ctx()
    ctx.budget_s = 2.5
    with pytest.raises(AllModelsFailed) as info:
        await Executor(ctx, Emitter()).run(_req(), [_cand(paid)])
    assert info.value.last_error.message == "the request ran out of time"  # not "no data for 0s"
