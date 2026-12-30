"""Executor failover: next provider, key rotation, mid-stream resets, breakers, refusals, hedging."""
from __future__ import annotations

import asyncio
import time

import pytest

from app.engine.classifier import Classification
from app.engine.context import ChatContext
from app.engine.events import Emitter
from app.engine.executor import AllModelsFailed, Executor
from app.engine.pipeline import failure_message
from app.engine.router import Candidate
from app import settings_store
from app.plans import PLANS
from app.providers.base import (
    GenerateRequest, ModelSpec, ProviderAdapter, ProviderError, ProviderSpec, StreamChunk, Usage,
)
from app.providers.catalog import q
from app.providers.keys import KeyPool
from app.providers.registry import QUOTA_KEY, registry


class FakeAdapter(ProviderAdapter):
    """Plays a script: each call pops one action (ok | midstream | refusal | ProviderError)."""

    kind = "fake"

    def __init__(self, spec: ProviderSpec, script: list):
        self.spec = spec
        self.script = list(script)
        self.calls: list[tuple[str, str | None]] = []

    async def generate(self, model, req, api_key):
        self.calls.append((model.id, api_key))
        action = self.script.pop(0) if self.script else "ok"
        if isinstance(action, str) and action.startswith("slow:"):  # silent for a while, then answers
            await asyncio.sleep(float(action.split(":", 1)[1]))
            action = "ok"
        if isinstance(action, ProviderError):
            raise action
        if action == "midstream":
            yield StreamChunk(text="partial words ")
            raise ProviderError("server", "connection reset", status=502)
        if action == "refusal":
            yield StreamChunk(finish_reason="refusal")
            return
        yield StreamChunk(text=f"answer from {model.id}")
        yield StreamChunk(usage=Usage(input_tokens=12, output_tokens=6), finish_reason="stop")


def _ctx() -> ChatContext:
    return ChatContext(
        task_id="t1", user_id="u1", is_guest=False, is_admin=False, plan=PLANS["free"], conversation_id="c1",
        user_message_id="m1", prompt="hello", history=[], attachments=[],
        classification=Classification("chat", "medium", 0.9, "heuristic"), strategy="single",
        tiers=frozenset({"free"}), weights={"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15},
    )


def _model(provider: str) -> ModelSpec:
    return ModelSpec(id=f"{provider}/m", provider_id=provider, api_name="m", display_name=f"{provider.upper()} model",
                     quality=q(0.85), price_in=1.0, price_out=2.0, ttft_ms=40)


@pytest.fixture
def setup(monkeypatch, fresh_health):
    """Two fake providers (A with two keys, B with one) wired into the live registry."""
    spec_a = ProviderSpec(id="pa", name="Provider A", kind="fake")
    spec_b = ProviderSpec(id="pb", name="Provider B", kind="fake")
    model_a, model_b = _model("pa"), _model("pb")
    spec_a.models, spec_b.models = [model_a], [model_b]
    keys = KeyPool()
    keys.set_keys("pa", [("ka1", "a-1", "secret-a-1", "env"), ("ka2", "a-2", "secret-a-2", "env")])
    keys.set_keys("pb", [("kb1", "b-1", "secret-b-1", "env")])
    monkeypatch.setattr(registry, "providers", {"pa": spec_a, "pb": spec_b})
    monkeypatch.setattr(registry, "models", {model_a.id: model_a, model_b.id: model_b})
    monkeypatch.setattr(registry, "keys", keys)

    def build(script_a: list, script_b: list):
        adapter_a, adapter_b = FakeAdapter(spec_a, script_a), FakeAdapter(spec_b, script_b)
        monkeypatch.setattr(registry, "adapters", {"pa": adapter_a, "pb": adapter_b})
        ctx = _ctx()
        em = Emitter()
        candidates = [Candidate(m, 1.0 - i * 0.1, {}, {}, "chat", "medium", reason="test") for i, m in enumerate((model_a, model_b))]
        return Executor(ctx, em), em, ctx, candidates, adapter_a, adapter_b

    return build


def _events(em: Emitter) -> list[tuple[str, dict]]:
    out = []
    while not em.queue.empty():
        item = em.queue.get_nowait()
        if item is not None:
            out.append(item)
    return out


def _req() -> GenerateRequest:
    return GenerateRequest(messages=[{"role": "user", "content": "hello"}], system="You are [[MODEL]].")


async def test_fails_over_to_next_provider(setup):
    ex, em, ctx, cands, a, b = setup([ProviderError("server", "upstream 503", status=503)], ["ok"])
    result = await ex.run(_req(), cands)
    assert result.model.provider_id == "pb"
    assert result.text == "answer from pb/m"
    kinds = [e for e, _ in _events(em)]
    assert kinds.count("fallback") == 1
    assert [u.success for u in ctx.usage] == [False, True]
    assert ctx.fallbacks[0]["reason"] == "the provider had an outage"


async def test_rate_limited_key_rotates_to_next_key(setup):
    ex, em, ctx, cands, a, b = setup([ProviderError("rate_limit", "429", status=429, retry_after=30), "ok"], [])
    result = await ex.run(_req(), cands)
    assert result.model.provider_id == "pa"  # same model, other key
    assert [call[1] for call in a.calls] == ["secret-a-1", "secret-a-2"]
    assert b.calls == []
    assert "fallback" not in [e for e, _ in _events(em)]
    assert registry.keys.keys("pa")[0].status == "cooling"


async def test_invalid_key_is_parked(setup):
    ex, em, ctx, cands, a, b = setup([ProviderError("auth", "401", status=401), "ok"], [])
    await ex.run(_req(), cands)
    assert registry.keys.keys("pa")[0].status == "invalid"


async def test_midstream_failure_resets_the_lane(setup):
    ex, em, ctx, cands, a, b = setup(["midstream"], ["ok"])
    result = await ex.run(_req(), cands)
    fallback = next(data for event, data in _events(em) if event == "fallback")
    assert fallback["reset"] is True
    assert em.lane_text("main") == "answer from pb/m"
    assert result.model.provider_id == "pb"
    assert ctx.usage[0].output_tokens > 0  # the partial stream was still accounted for


async def test_refusal_is_not_rerouted(setup):
    ex, em, ctx, cands, a, b = setup(["refusal"], ["ok"])
    result = await ex.run(_req(), cands)
    assert result.finish_reason == "refusal"
    assert b.calls == []


async def test_all_models_failing_raises(setup):
    err = ProviderError("server", "down", status=500)
    ex, em, ctx, cands, a, b = setup([err, err, err], [err, err])
    with pytest.raises(AllModelsFailed):
        await ex.run(_req(), cands)


async def test_breaker_opens_after_repeated_outages(setup, fresh_health):
    err = ProviderError("server", "down", status=500)
    for _ in range(3):
        ex, em, ctx, cands, a, b = setup([err], ["ok"])
        await ex.run(_req(), cands)
    assert fresh_health.status("pa") == "down"
    ex, em, ctx, cands, a, b = setup(["ok"], ["ok"])
    result = await ex.run(_req(), cands)
    assert result.model.provider_id == "pb" and a.calls == []  # open circuit: A is skipped entirely


async def test_model_name_is_filled_into_system_prompt(setup):
    seen = {}

    class Spy(FakeAdapter):
        async def generate(self, model, req, api_key):
            seen["system"] = req.system
            async for chunk in super().generate(model, req, api_key):
                yield chunk

    ex, em, ctx, cands, a, b = setup(["ok"], [])
    registry.adapters["pa"] = Spy(a.spec, ["ok"])
    await ex.run(_req(), cands)
    assert seen["system"] == "You are PA model."


def test_switch_messages_read_as_sentences():
    err = ProviderError.from_status(400, "messages: unexpected field")
    assert err.kind == "bad_request" and err.predicate == "couldn't take this request"


@pytest.mark.parametrize("status,message", [
    (400, "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to purchase credits."),
    (429, "You exceeded your current quota, please check your plan and billing details."),
    (402, "Payment Required"),
])
def test_empty_accounts_count_as_billing_problems(status, message):
    assert ProviderError.from_status(status, message).kind == "payment"


async def test_account_without_credit_parks_the_key(setup):
    broke = ProviderError.from_status(400, "Your credit balance is too low to access the Anthropic API.")
    ex, em, ctx, cands, a, b = setup([broke, broke], ["ok"])
    result = await ex.run(_req(), cands)
    assert result.model.provider_id == "pb"
    assert [k.status for k in registry.keys.keys("pa")] == ["quota", "quota"]  # not retried on every request
    step = next(data["text"] for event, data in _events(em) if event == "thinking" and data["stage"] == "switching")
    assert step == "PA model is out of credit on its account. Switching to PB model…"


# ------------------------------------------------------- a model's own problems
async def test_a_retired_model_does_not_rule_out_its_providers_key(monkeypatch, fresh_health):
    """A 404 for one model is that model's problem: the same key still serves the provider's other models.
    (It used to park the key too, so every model of the provider was skipped: an early give-up.)"""
    spec = ProviderSpec(id="pg", name="Provider G", kind="fake")
    gone, new = (ModelSpec(id=f"pg/{n}", provider_id="pg", api_name=n, display_name=f"{n} model", quality=q(0.9 - i * 0.1),
                           price_in=1.0, price_out=2.0, ttft_ms=40) for i, n in enumerate(("old", "new")))
    spec.models = [gone, new]
    keys = KeyPool()
    keys.set_keys("pg", [("kg1", "g-1", "secret-g-1", "env")])  # one key only
    adapter = FakeAdapter(spec, [ProviderError("not_found", "model retired", status=404), "ok"])
    monkeypatch.setattr(registry, "providers", {"pg": spec})
    monkeypatch.setattr(registry, "models", {gone.id: gone, new.id: new})
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(registry, "adapters", {"pg": adapter})
    monkeypatch.setattr(registry, "unavailable", set())
    monkeypatch.setattr(registry, "retired", {})
    monkeypatch.setattr(registry, "_spawn", lambda coro: coro.close())  # don't write to the settings store
    ctx = _ctx()
    cands = [Candidate(m, 1.0 - i * 0.1, {}, {}, "chat", "medium", reason="test") for i, m in enumerate((gone, new))]
    result = await Executor(ctx, Emitter()).run(_req(), cands)
    assert result.model.id == "pg/new"
    assert adapter.calls == [("pg/old", "secret-g-1"), ("pg/new", "secret-g-1")]
    assert keys.keys("pg")[0].status == "active"
    assert "pg/old" in registry.retired_ids() and "pg/old" in registry.unavailable


async def test_a_retired_model_stays_hidden_while_the_provider_still_lists_it(monkeypatch):
    spec = ProviderSpec(id="pg", name="Provider G", kind="fake")
    gone, new = (ModelSpec(id=f"pg/{n}", provider_id="pg", api_name=n, display_name=n, quality=q(0.8), price_in=1.0,
                           price_out=2.0) for n in ("old", "new"))
    spec.models = [gone, new]
    monkeypatch.setattr(registry, "providers", {"pg": spec})
    monkeypatch.setattr(registry, "custom", {})
    monkeypatch.setattr(registry, "discovered", {})
    monkeypatch.setattr(registry, "discovery_info", {})
    monkeypatch.setattr(registry, "unavailable", set())
    monkeypatch.setattr(registry, "retired", {"pg/old": time.time()})

    async def no_rebuild() -> None:
        return None

    monkeypatch.setattr(registry, "rebuild", no_rebuild)
    await registry.apply_listing("pg", [{"id": "old"}, {"id": "new"}])
    assert "pg/old" in registry.unavailable and "pg/new" not in registry.unavailable


async def test_stalled_connections_get_one_more_try_when_nobody_is_left(setup, monkeypatch):
    monkeypatch.setattr("app.engine.executor.SECOND_TRY_WAIT_S", 0.0)
    stalled = ProviderError("timeout", "connect")
    ex, em, ctx, cands, a, b = setup([stalled, "ok"], [ProviderError("network", "reset"), "ok"])
    result = await ex.run(_req(), cands)
    assert result.model.id == "pa/m" and len(a.calls) == 2 and len(b.calls) == 1
    # Only once, and never for a model that refused or broke.
    ex, em, ctx, cands, a, b = setup([stalled] * 5, [ProviderError("server", "down", status=500)] * 5)
    with pytest.raises(AllModelsFailed):
        await ex.run(_req(), cands)
    assert len(a.calls) == 2 and len(b.calls) == 1


# ------------------------------------------------------------ a picked model
async def test_picked_model_is_never_swapped_for_another(setup):
    err = ProviderError("server", "down", status=500)
    ex, em, ctx, cands, a, b = setup([err, err], ["ok"])
    with pytest.raises(AllModelsFailed) as info:
        await ex.run(_req(), cands[:1], exclusive=True)
    assert b.calls == [] and len(a.calls) == 2  # one more try of the same model, then it stops
    assert [m.id for m, _ in info.value.failures] == ["pa/m", "pa/m"]


async def test_picked_model_gets_one_more_try_after_a_passing_error(setup):
    ex, em, ctx, cands, a, b = setup([ProviderError("timeout", "slow")], [])
    result = await ex.run(_req(), cands[:1], exclusive=True)
    assert result.model.id == "pa/m" and len(a.calls) == 2
    events = _events(em)
    assert any(e == "thinking" and d["stage"] == "retrying" for e, d in events)
    assert "fallback" not in [e for e, _ in events]


async def test_picked_model_still_uses_its_providers_other_keys(setup):
    ex, em, ctx, cands, a, b = setup([ProviderError("auth", "401", status=401), "ok"], [])
    result = await ex.run(_req(), cands[:1], exclusive=True)
    assert result.model.id == "pa/m"
    assert [call[1] for call in a.calls] == ["secret-a-1", "secret-a-2"]


async def test_picked_model_is_tried_even_with_an_open_breaker(setup, fresh_health):
    err = ProviderError("server", "down", status=500)
    for _ in range(3):
        ex, em, ctx, cands, a, b = setup([err], ["ok"])
        await ex.run(_req(), cands)
    assert fresh_health.status("pa") == "down"
    ex, em, ctx, cands, a, b = setup(["ok"], [])
    result = await ex.run(_req(), cands[:1], exclusive=True)
    assert result.model.provider_id == "pa"  # it's the only model the user wants, so it gets its chance


async def test_failure_message_names_the_picked_model_and_the_real_reason(setup):
    ex, em, ctx, cands, a, b = setup([], [])
    for key in registry.keys.keys("pa"):
        key.status, key.cooldown_until = "quota", time.monotonic() + 3600
    ctx.pinned_model = "pa/m"
    broke = ProviderError("payment", "no credit", status=402)
    code, message, retryable = failure_message(ctx, AllModelsFailed(broke, 1, [(cands[0].model, broke)]))
    assert code == "model_failed" and retryable is False
    assert message == ("PA model couldn't answer because Provider A is out of credit on its account. "
                       "You weren't charged. Pick another model, or choose Auto.")


async def test_failure_message_in_auto_never_says_offline(setup):
    ex, em, ctx, cands, a, b = setup([], [])
    down = ProviderError("server", "down", status=503)
    code, message, retryable = failure_message(ctx, AllModelsFailed(down, 2, [(c.model, down) for c in cands]))
    assert code == "all_failed" and retryable is True
    assert "offline" not in message.lower() and "2 models" in message
    cut = ProviderError("network", "getaddrinfo failed")
    _, message, retryable = failure_message(ctx, AllModelsFailed(cut, 2, [(c.model, cut) for c in cands]))
    assert "internet connection" in message and retryable is True
    _, message, _ = failure_message(ctx, AllModelsFailed(cut, 2, [(cands[0].model, cut), (cands[1].model, down)]))
    assert "internet" not in message  # one of them did answer, so the connection works


# --------------------------------------------------------------------- hedging
async def test_silent_model_is_hedged_and_the_backup_wins(setup, override, fresh_health):
    override("hedge_after_s", 0.2)
    ex, em, ctx, cands, a, b = setup(["slow:5"], ["ok"])
    result = await asyncio.wait_for(ex.run(_req(), cands), timeout=3)
    assert result.model.provider_id == "pb"
    assert em.lane_text("main") == "answer from pb/m"  # nothing from the slow model reached the lane
    events = _events(em)
    fallback = next(data for event, data in events if event == "fallback")
    assert fallback["reason"] == "it was slow to start" and fallback["reset"] is False
    assert any(e == "thinking" and d["stage"] == "hedging" for e, d in events)
    assert fresh_health.ttft(cands[0].model) > 40  # the router learns that A is slow to start
    assert [u.success for u in ctx.usage] == [True]  # the cancelled attempt isn't a failure


async def test_primary_that_answers_first_keeps_the_lane(setup, override):
    override("hedge_after_s", 0.15)
    ex, em, ctx, cands, a, b = setup(["slow:0.4"], ["slow:5"])
    result = await asyncio.wait_for(ex.run(_req(), cands), timeout=3)
    assert result.model.provider_id == "pa"
    assert len(b.calls) == 1  # the backup started, then was cancelled
    assert "fallback" not in [e for e, _ in _events(em)]


async def test_backup_failure_does_not_sink_a_slow_primary(setup, override):
    override("hedge_after_s", 0.1)
    ex, em, ctx, cands, a, b = setup(["slow:0.5"], [ProviderError("server", "down", status=503)])
    result = await asyncio.wait_for(ex.run(_req(), cands), timeout=3)
    assert result.model.provider_id == "pa"


async def test_a_backup_that_fails_is_replaced_by_the_next_one(setup, override, monkeypatch):
    """The first model hangs and the first backup's account is empty: the user used to wait out the hang."""
    override("hedge_after_s", 0.1)
    empty = ProviderError.from_status(400, "Your credit balance is too low to access the API")
    ex, em, ctx, cands, a, b = setup(["slow:5"], [empty])
    spec_c = ProviderSpec(id="pc", name="Provider C", kind="fake")
    model_c = _model("pc")
    spec_c.models = [model_c]
    registry.keys.set_keys("pc", [("kc1", "c-1", "secret-c-1", "env")])
    monkeypatch.setitem(registry.providers, "pc", spec_c)
    monkeypatch.setitem(registry.models, model_c.id, model_c)
    monkeypatch.setitem(registry.adapters, "pc", FakeAdapter(spec_c, ["ok"]))
    cands.append(Candidate(model_c, 0.7, {}, {}, "chat", "medium", reason="test"))
    result = await asyncio.wait_for(ex.run(_req(), cands), timeout=3)
    assert result.model.provider_id == "pc" and em.lane_text("main") == "answer from pc/m"
    assert registry.keys.keys("pb")[0].status == "quota"  # and it isn't asked again for a while


@pytest.mark.parametrize("status,message", [
    (429, "You have no credits remaining. Add credits to continue using the API."),
    (402, "You need positive balance to do inference."),
    (403, "You need a subscription to access this API."),
    (400, "Your credit balance is too low to access the Anthropic API."),
])
def test_empty_accounts_are_recognised(status, message):
    assert ProviderError.from_status(status, message).kind == "payment"


def test_an_ordinary_rate_limit_is_not_an_empty_account():
    assert ProviderError.from_status(429, "Rate limit reached, try again in 2s").kind == "rate_limit"


async def test_out_of_credit_keys_stay_parked_after_a_restart(setup, client):
    setup([], [])
    key_a, key_b = registry.keys.keys("pa")[0], registry.keys.keys("pb")[0]
    registry.keys.report_failure(key_b, ProviderError("payment", "empty"))
    registry.remember_quota(key_b, None)
    await asyncio.gather(*registry._tasks, return_exceptions=True)
    registry.keys.restore(key_b)  # what a restart does: fresh state
    registry._restore_quota()
    assert not key_b.usable() and key_a.usable()
    registry.forget_quota(key_b)  # topped up: it answered again
    await asyncio.gather(*registry._tasks, return_exceptions=True)
    registry.keys.restore(key_b)
    registry._restore_quota()
    assert key_b.usable()


async def test_an_account_that_stays_empty_is_skipped_longer_each_time(setup, client):
    """1 hour, then 2, then 4 (at most a day), across restarts: the first question after a break shouldn't
    wait for every empty account to refuse it again."""
    setup([], [])
    key = registry.keys.keys("pb")[0]
    parked = []
    for _ in range(3):
        registry.keys.report_failure(key, ProviderError("payment", "empty"))
        registry.remember_quota(key, None, "payment")
        await asyncio.gather(*registry._tasks, return_exceptions=True)
        saved = settings_store.get(QUOTA_KEY)[key.id]
        parked.append(round((saved["until"] - time.time()) / 3600))
    assert parked == [1, 2, 4]
    registry.keys.restore(key)
    registry._restore_quota()
    assert not key.usable() and key.cooldown_until - time.monotonic() > 3.5 * 3600
    registry.forget_quota(key)  # it answered: topped up, the count starts again
    await asyncio.gather(*registry._tasks, return_exceptions=True)
    assert key.id not in settings_store.get(QUOTA_KEY)


async def test_a_rejected_key_stays_parked_after_a_restart(setup, client):
    setup([], [])
    key = registry.keys.keys("pb")[0]
    assert registry.keys.report_failure(key, ProviderError("auth", "Incorrect API key")) == "invalid"
    registry.remember_quota(key, None, "invalid")
    await asyncio.gather(*registry._tasks, return_exceptions=True)
    registry.keys.restore(key)
    registry._restore_quota()
    assert key.status == "invalid" and not key.usable()


async def test_empty_accounts_do_not_use_up_the_attempts(setup, monkeypatch):
    """Three empty accounts in front of a working one, with only two attempts allowed (as website helpers have)."""
    ex, em, ctx, cands, a, b = setup([ProviderError("payment", "empty")] * 2, [ProviderError("payment", "empty")])
    for pid, script in (("pc", [ProviderError("payment", "empty")]), ("pd", ["ok"])):
        spec, model = ProviderSpec(id=pid, name=pid, kind="fake"), _model(pid)
        spec.models = [model]
        registry.keys.set_keys(pid, [(f"k-{pid}", pid, f"secret-{pid}", "env")])
        monkeypatch.setitem(registry.providers, pid, spec)
        monkeypatch.setitem(registry.models, model.id, model)
        monkeypatch.setitem(registry.adapters, pid, FakeAdapter(spec, script))
        cands.append(Candidate(model, 0.5, {}, {}, "chat", "medium", reason="test"))
    result = await ex.run(_req(), cands, stream=False, max_attempts=2)
    assert result.model.provider_id == "pd"


async def test_helpers_are_not_hedged(setup, override):
    override("hedge_after_s", 0.1)
    ex, em, ctx, cands, a, b = setup(["slow:0.4"], ["ok"])
    result = await ex.run(_req(), cands, stream=False)
    assert result.model.provider_id == "pa" and b.calls == []


async def test_hedging_can_be_switched_off(setup, override):
    override("hedge_after_s", 0.1)
    override("hedge_requests", False)
    ex, em, ctx, cands, a, b = setup(["slow:0.4"], ["ok"])
    result = await ex.run(_req(), cands)
    assert result.model.provider_id == "pa" and b.calls == []


async def test_a_silent_model_gets_a_sibling_backup_when_no_other_provider_can_answer(monkeypatch, override, fresh_health):
    """With every other provider out of credit there used to be no backup at all: the user waited 75 s on one
    silent model while another model on the same key answered in seconds."""
    override("hedge_after_s", 0.2)
    spec = ProviderSpec(id="pg", name="Provider G", kind="fake")
    stuck, sibling = (ModelSpec(id=f"pg/{n}", provider_id="pg", api_name=n, display_name=f"{n} model",
                                quality=q(0.9 - i * 0.1), price_in=1.0, price_out=2.0, ttft_ms=40)
                      for i, n in enumerate(("stuck", "sibling")))
    spec.models = [stuck, sibling]
    keys = KeyPool()
    keys.set_keys("pg", [("kg1", "g-1", "secret-g-1", "env")])
    monkeypatch.setattr(registry, "providers", {"pg": spec})
    monkeypatch.setattr(registry, "models", {stuck.id: stuck, sibling.id: sibling})
    monkeypatch.setattr(registry, "keys", keys)
    monkeypatch.setattr(registry, "adapters", {"pg": FakeAdapter(spec, ["slow:5", "ok"])})
    cands = [Candidate(m, 1.0 - i * 0.1, {}, {}, "chat", "medium", reason="test") for i, m in enumerate((stuck, sibling))]
    started = time.monotonic()
    result = await asyncio.wait_for(Executor(_ctx(), Emitter()).run(_req(), cands), timeout=3)
    assert result.model.id == "pg/sibling" and time.monotonic() - started < 2


def test_a_long_learned_start_never_delays_the_backup_past_30s(setup, fresh_health):
    ex, em, ctx, cands, a, b = setup([], [])
    model = cands[0].model
    fresh_health.model_stats(model.id).ttft_ms = 60_000  # it once took a minute to start
    assert ex._hedge_after(model) == 30.0


async def test_a_model_that_stays_silent_ranks_lower_until_it_answers(setup, fresh_health):
    ex, em, ctx, cands, a, b = setup([ProviderError("timeout", "no data for 45s")], ["ok"])
    model = cands[0].model
    before = fresh_health.reliability(model)
    result = await ex.run(_req(), cands)
    assert result.model.provider_id == "pb"
    assert fresh_health.reliability(model) < before * 0.5  # the next requests try its peers first
    fresh_health.record_success(model, 900, 300, 50)
    assert fresh_health.model_stats(model.id).stalled_until == 0.0 and fresh_health.reliability(model) > 0.6


async def test_balance_learned_from_a_refusal_goes_straight_to_what_it_can_pay_for(fresh_health):
    from app.providers.base import ModelSpec, ProviderError
    from app.providers.registry import QUOTA_KEY, registry

    err = ProviderError.from_status(402, "This request requires more credits, or fewer max_tokens. You requested up to "
                                         "12000 tokens, but can only afford 4000.")
    assert err.kind == "unaffordable" and not err.key_scoped and err.affordable_tokens == 4000
    assert ProviderError.from_status(402, "Insufficient credits").kind == "payment"

    def model(name: str, price: float) -> ModelSpec:
        return ModelSpec(id=f"openrouter/{name}", provider_id="openrouter", api_name=name, display_name=name,
                         quality={"chat": 0.9}, price_in=price / 4, price_out=price, context_window=128_000,
                         max_output=32_000, speed_tps=50, ttft_ms=900, tier="free", capabilities=frozenset({"text"}))

    strong, cheap, free = model("strong", 25.0), model("cheap", 1.4), model("free", 0.0)
    registry._balance.clear()
    assert registry.affordable(strong, 12_000)  # nothing known yet
    registry.learn_balance(strong, 4000)  # about 10 cents left
    assert not registry.affordable(strong, 12_000)
    assert registry.affordable(cheap, 12_000) and registry.affordable(free, 12_000)
    registry._balance.clear()


async def test_aggregator_keeps_places_for_cheap_and_free_models():
    from app.providers import profiles
    from app.providers.catalog import CLOUD_BY_ID

    for name in ("anthropic/claude-fable-5.1:batch", "~z-ai/glm-latest", "z-ai/glm-5.3-flash:tee"):
        assert profiles.match(name) is None
    spec = CLOUD_BY_ID["openrouter"]
    item = {"id": "z-ai/glm-5.3", "pricing": {"prompt": "0.0000004", "completion": "0.0000014"}}
    found = profiles.build_discovered(spec, item, profiles.match(item["id"]))
    assert found.price_out == 1.4 and found.q("chat") > 0.85

async def test_one_busy_model_does_not_take_its_provider_down(fresh_health):
    import httpx
    from app.providers.base import ModelSpec, ProviderError
    from app.providers.catalog import CLOUD_BY_ID
    from app.providers.health import health
    from app.providers.openai_compat import OpenAICompatAdapter

    def model(name: str) -> ModelSpec:
        return ModelSpec(id=f"openrouter/{name}", provider_id="openrouter", api_name=name, display_name=name,
                         quality={"chat": 0.9}, price_in=0, price_out=0, context_window=128_000, max_output=32_000,
                         speed_tps=50, ttft_ms=900, tier="free", capabilities=frozenset({"text"}))

    async with httpx.AsyncClient() as http:
        router_ = OpenAICompatAdapter(CLOUD_BY_ID["openrouter"], http)
        google = OpenAICompatAdapter(CLOUD_BY_ID["google"], http)
        busy = router_._one_model(ProviderError.from_status(502, "Provider returned error"))
        spent = google._one_model(ProviderError.from_status(429, "You exceeded your current quota, please check your plan"))
        real_outage = router_._one_model(ProviderError.from_status(500, "Internal server error"))
    assert busy.kind == "model_busy" and not busy.key_scoped and not busy.provider_scoped
    assert spent.kind == "model_quota" and not spent.key_scoped  # Google's other models keep answering
    assert real_outage.kind == "server"
    for name in ("a", "b", "c", "d"):
        assert health.record_failure(model(name), busy) is None
    assert not health.allow(model("a"))  # skipped for a few minutes
    assert health.allow(model("e"))  # the rest of OpenRouter is untouched


async def test_a_provider_with_a_used_up_free_limit_doesnt_eat_every_try(setup):
    spent = ProviderError("model_quota", "quota exceeded for free tier", status=429)
    ex, em, ctx, cands, a, b = setup([spent] * 20, ["ok"])
    many = []
    for i in range(12):
        m = ModelSpec(id=f"pa/m{i}", provider_id="pa", api_name=f"m{i}", display_name=f"A {i}", quality=q(0.9), price_in=0, price_out=0, ttft_ms=40)
        registry.models[m.id] = m
        many.append(Candidate(m, 2.0 - i * 0.01, {}, {}, "chat", "medium", reason="test"))
    result = await ex.run(_req(), [*many, cands[1]], max_attempts=3)
    assert result.model.provider_id == "pb" and len(a.calls) == 2
    a.calls.clear()  # the next step of the same request goes straight to the one that answers
    assert (await ex.run(_req(), [*many, cands[1]], max_attempts=3)).model.provider_id == "pb" and a.calls == []


async def test_used_up_limits_are_named(setup):
    ex, em, ctx, cands, a, b = setup([], [])
    spent, broke = ProviderError("model_quota", "limit", status=429), ProviderError("payment", "no credit", status=402)
    code, message, _ = failure_message(ctx, AllModelsFailed(broke, 2, [(cands[0].model, spent), (cands[1].model, broke)]))
    assert code == "limits_reached" and "used up" in message and "weren't charged" in message


async def test_an_account_without_credit_still_finds_its_free_models(setup, monkeypatch):
    ex, em, ctx, cands, a, b = setup([], [])
    for key in registry.keys.keys("pa"):
        key.blocked_until["paid"] = time.monotonic() + 3600
    seen: list = []

    async def list_models(api_key):
        return [{"id": "free-one", "key": api_key}]

    async def apply_listing(provider_id, listed):
        seen.append((provider_id, listed[0]["key"]))

    monkeypatch.setattr(a, "list_models", list_models, raising=False)
    monkeypatch.setattr(registry, "apply_listing", apply_listing)
    await registry.discover("pa")
    assert seen and seen[0][0] == "pa" and seen[0][1].startswith("secret-a")


def test_a_used_up_limit_is_waited_out_even_after_a_restart(fresh_health):
    import json as js
    import time as clock

    from app.providers.health import HealthMonitor
    from app.providers.openai_compat import _error_text, _google_wait

    def body(quota: str, **more) -> str:
        details = [{"violations": [{"quotaId": quota}]}, *([more] if more else [])]
        return js.dumps([{"error": {"code": 429, "message": "You exceeded your current quota, please check your plan", "details": details}}])

    daily, minute = body("GenerateRequestsPerDayPerProjectPerModel-FreeTier", retryDelay="31s"), body("GenerateRequestsPerMinutePerProject", retryDelay="31s")
    assert _error_text(daily).startswith("You exceeded")
    assert (clock.time() + _google_wait(daily)) % 86_400 == pytest.approx(8 * 3_600, abs=5) and _google_wait(minute) == 33 and _google_wait("{}") is None

    m = ModelSpec(id="pa/x", provider_id="pa", api_name="x", display_name="X", quality=q(0.9), price_in=0, price_out=0, ttft_ms=40)
    left = lambda h: h.model_stats("pa/x").paused_until - clock.monotonic()  # noqa: E731
    h = HealthMonitor()
    h.record_failure(m, ProviderError("model_quota", "limit", status=429, retry_after=33))
    assert 50 < left(h) <= 60  # a limit per minute doesn't cost the model an hour
    h.record_failure(m, ProviderError("model_quota", "limit", status=429, retry_after=33))
    assert 290 < left(h) <= 300  # it wasn't over yet: wait longer
    h.record_failure(m, ProviderError("model_quota", "limit", status=429, retry_after=40_000))
    again = HealthMonitor()
    again.restore(js.loads(js.dumps(h.export())))
    assert not again.allow(m) and left(again) == pytest.approx(40_000, abs=5)
    again.record_success(m, 100, 50, None)
    assert again.allow(m) and "paused_to" not in again.export()["pa/x"]


# ------------------------------------------------------- nobody is free right now
async def test_nobody_free_waits_for_the_one_that_is_back_soonest(setup, monkeypatch, fresh_health):
    """Every model was on a short break, and the request failed at once without asking anybody."""
    monkeypatch.setattr("app.engine.executor.BUSY_WAIT_S", 0.2)
    ex, em, ctx, cands, a, b = setup(["ok"], ["ok"])
    fresh_health.record_failure(cands[0].model, ProviderError("model_busy", "busy"))
    fresh_health.record_failure(cands[1].model, ProviderError("model_quota", "daily", retry_after=40_000))
    with pytest.raises(AllModelsFailed):  # a helper doesn't wait
        await ex.run(_req(), cands)
    assert a.calls == [] and b.calls == []
    result = await ex.run(_req(), cands, patient=True)
    assert result.model.id == "pa/m" and b.calls == []  # a used-up daily limit isn't waited for


async def test_waiting_ends_when_the_model_stays_busy(setup, monkeypatch, fresh_health):
    monkeypatch.setattr("app.engine.executor.BUSY_WAIT_S", 0.05)
    busy = ProviderError("model_busy", "busy", status=502)
    ex, em, ctx, cands, a, b = setup([busy] * 9, [ProviderError("bad_request", "no", status=400)] * 9)
    real = asyncio.sleep
    monkeypatch.setattr("app.engine.executor.asyncio.sleep", lambda s: real(min(s, 0.05)))
    with pytest.raises(AllModelsFailed):
        await ex.run(_req(), cands, patient=True)
    assert len(a.calls) == 2 and len(b.calls) == 1  # once more for the busy one, never for a real refusal


async def test_a_keys_limit_is_waited_out_exactly(setup, fresh_health):
    ex, em, ctx, cands, a, b = setup(["ok"], [])
    for key in registry.keys.keys("pa"):
        registry.keys.report_failure(key, ProviderError("rate_limit", "slow down", status=429, retry_after=0.4))
    registry.keys.report_failure(registry.keys.keys("pb")[0], ProviderError("payment", "empty", status=402))
    assert registry.keys.wait_left("pb") == float("inf") and 0 < registry.keys.wait_left("pa") <= 0.4
    started = time.monotonic()
    result = await ex.run(_req(), cands, patient=True)
    assert result.model.id == "pa/m" and len(a.calls) == 1 and time.monotonic() - started >= 0.4


def test_resting_models_rank_last_and_only_when_asked(setup, fresh_health):
    from app.engine import router

    ex, em, ctx, cands, a, b = setup([], [])
    first, second = cands[0].model, cands[1].model
    rank = lambda **kw: [c.model.id for c in router.rank("chat", "medium", {"free"}, ctx.weights, **kw)]  # noqa: E731
    fresh_health.record_failure(first, ProviderError("model_busy", "busy"))
    assert rank() == [second.id] and rank(resting=True) == [second.id, first.id]
    fresh_health.record_failure(first, ProviderError("model_quota", "daily", retry_after=40_000))
    assert rank(resting=True) == [second.id]
    team = router.pick_team(cands, 2)
    assert [c.model.id for c in team] == [second.id]  # nobody waits for a draft


async def test_small_quick_models_keep_their_places(monkeypatch):
    """Twelve big Gemini models took every place, so the small one with its own free limit was never used."""
    from app.providers.catalog import CLOUD_BY_ID

    async def no_rebuild() -> None:
        return None

    monkeypatch.setattr(registry, "providers", {"google": CLOUD_BY_ID["google"]})
    for name, value in (("custom", {}), ("discovered", {}), ("discovery_info", {}), ("unavailable", set()), ("retired", {})):
        monkeypatch.setattr(registry, name, value)
    monkeypatch.setattr(registry, "rebuild", no_rebuild)
    names = [f"gemini-9.{i}-{kind}" for i in range(8) for kind in ("pro", "flash")] + ["gemini-9-flash-lite", "gemini-flash-lite-latest"]
    await registry.apply_listing("google", [{"id": n} for n in names])
    kept = [m.api_name for m in registry.discovered["google"]]
    assert len(kept) == 14 and kept[-2:] == ["gemini-flash-lite-latest", "gemini-9-flash-lite"]
    assert "vision" in registry.discovered["google"][-1].capabilities


async def test_nobody_could_be_asked_is_said_plainly(setup):
    ex, em, ctx, cands, a, b = setup([], [])
    code, message, retryable = failure_message(ctx, AllModelsFailed(None, 0, []))
    assert code == "limits_reached" and "resting" in message and "weren't charged" in message and retryable


# ----------------------------------------------------------- pictures nobody can read
@pytest.mark.parametrize("strategy,prompt,goes_on", [("pipeline", "make a site like this", True), ("agent", "build this", True),
                                                     ("pipeline", "", False), ("fusion", "what is this?", False)])
async def test_a_picture_nobody_can_read_doesnt_sink_the_job(setup, strategy, prompt, goes_on):
    from app.engine.router import NoModelAvailable
    from app.engine.strategies import describe_images

    ex, em, ctx, cands, a, b = setup([], [])  # neither model can see
    ctx.strategy, ctx.prompt, ctx.images = strategy, prompt, [{"name": "x.png", "mime": "image/png", "data": "", "width": 1, "height": 1}]
    if not goes_on:
        with pytest.raises((AllModelsFailed, NoModelAvailable)):
            await describe_images(ctx, em, ex)
        return
    await describe_images(ctx, em, ex)
    assert ctx.images == [] and "couldn't be read" in ctx.context_blocks[-1] and ctx.notes
    assert not ctx.needs()  # models that can't see may do the rest


# ------------------------------------------------------------- cut off by a restart
async def test_requests_cut_off_by_a_restart_are_closed_and_refunded(client):
    from sqlalchemy import select

    from app import credits
    from app.db import SessionLocal
    from app.engine.pipeline import close_interrupted
    from app.models import Task, User, uid

    async with SessionLocal() as session:
        user = User(id=uid(), email=f"{uid()}@cut.test", credits=50)
        session.add(user)
        await session.flush()
        done, cut = (Task(id=uid(), user_id=user.id, intent="chat", difficulty="easy", strategy="single", status=s) for s in ("done", "running"))
        session.add_all([done, cut])
        await session.flush()
        cut.credits_reserved = await credits.reserve(session, user.id, 8, cut.id, 1)
        await session.commit()
        ids = user.id, done.id, cut.id
    assert await close_interrupted() >= 1
    assert await close_interrupted() == 0
    async with SessionLocal() as session:
        assert await credits.balance_of(session, ids[0]) == 50
        rows = {t.id: t for t in (await session.scalars(select(Task).where(Task.user_id == ids[0]))).all()}
        assert rows[ids[1]].status == "done"
        assert (rows[ids[2]].status, rows[ids[2]].error) == ("failed", "interrupted") and rows[ids[2]].finished_at
