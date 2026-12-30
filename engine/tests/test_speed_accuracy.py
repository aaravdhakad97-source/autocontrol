"""Fast and right: exact tools, difficulty of short maths, backup racing, remembered speeds, checks that correct."""
from __future__ import annotations

import time
from datetime import date
from types import SimpleNamespace

import pytest

from app.engine import exact, strategies, understand
from app.engine.classifier import NEEDS_WORKING, classify
from app.engine.context import ChatContext
from app.engine.executor import Executor
from app.engine.events import Emitter
from app.engine.router import Candidate
from app.plans import PLANS
from app.providers.base import ModelSpec, ProviderError
from app.providers.catalog import q
from app.providers.health import HealthMonitor
from app.providers.keys import KeyPool
from app.providers.openai_compat import OpenAICompatAdapter, _piece

TODAY = date(2026, 12, 16)


def _ctx() -> ChatContext:
    return ChatContext(
        task_id="t1", user_id="u1", is_guest=False, is_admin=False, plan=PLANS["free"], conversation_id="c1",
        user_message_id="m1", prompt="hello", history=[], attachments=[], classification=classify("hello"), strategy="single",
        tiers=frozenset({"free"}), weights={"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15},
    )


# ------------------------------------------------------------------ exact tools
@pytest.mark.parametrize(("text", "part"), [
    ("How many times does the letter r appear in 'strawberry raspberry'?", "appears 6 times"),
    ("how many r's are in strawberry", "appears 3 times"),
    ("How many times does the letter r (either case) appear in: Carrier refrigerator repairer", "appears 10 times"),
    ("How many words are in 'the sea is wide'?", "has 4 words"),
    ("how many vowels are in 'education'", "has 5 vowels"),
    ("What day of the week was 15 August 1947?", "was a Friday"),
    ("If today is Wednesday, what day of the week will it be in 100 days?", "is Friday"),
    ("How many days between 1 January 2024 and March 1, 2024?", "is 60 days"),
    ("What date is it 100 days from today?", "Friday, 26 March 2027"),
    ("how many days until 25 December 2026", "9 days from today"),
])
def test_counting_and_dates_are_exact(text, part):
    assert part in " ".join(exact.facts(text, TODAY))


@pytest.mark.parametrize("text", [
    "Write a poem about the sea", "How many people live in India?", "What is a good name for a cat?",
    "How many of us are in danger", "Plan a 3 day trip to Goa", "What happened on 15 August 1947?",
    "How many planets are in the solar system?",
])
def test_exact_tool_stays_out_of_other_questions(text):
    assert exact.facts(text, TODAY) == []


# ------------------------------------------------------------------ difficulty
def test_short_maths_gets_real_thinking():
    for text in ("What is the remainder when 7^100 is divided by 13?",
                 "How many trailing zeros does 1000! have in base 12?"):
        found = classify(text)
        assert found.difficulty == "medium" and NEEDS_WORKING in found.signals
    assert classify("Write one sentence about rain that has exactly 9 words.").difficulty == "medium"
    assert classify("Which ocean is the deepest one?").difficulty == "medium"
    assert classify("What is the capital of Australia?").difficulty == "easy"
    assert classify("List exactly 5 fruits, one per line, all lowercase, no numbering or bullets, and nothing else.").difficulty == "easy"


def test_small_talk_goes_to_a_model_that_answers_at_once():
    from app.engine.router import _parts
    thinker = spec("p/thinker", capabilities=frozenset({"text", "reasoning"}))
    talker = spec("p/talker", capabilities=frozenset({"text"}))
    assert _parts(thinker, "chat", "easy")["speed"] < _parts(talker, "chat", "easy")["speed"]
    assert _parts(thinker, "chat", "hard")["speed"] == _parts(talker, "chat", "hard")["speed"]


def test_clear_messages_skip_the_reading_step():
    ctx = _ctx()
    ctx.strategy = "single"
    ctx.prompt = "Write a Python function that merges overlapping intervals and returns them sorted"
    ctx.classification = classify(ctx.prompt)
    assert not understand.needed(ctx)
    ctx.strategy = "pipeline"
    assert understand.needed(ctx)
    ctx.strategy, ctx.prompt = "single", "word " * 400
    assert understand.needed(ctx)


# ------------------------------------------------------------------ speed
def spec(mid: str, **kw) -> ModelSpec:
    return ModelSpec(id=mid, provider_id=mid.split("/")[0], api_name=mid, display_name=mid, quality=q(0.8), price_in=1, price_out=1, **kw)


def test_backup_starts_sooner_for_a_model_known_to_be_quick(fresh_health):
    ex = Executor(_ctx(), Emitter())
    model = spec("p/thinker", capabilities=frozenset({"text", "reasoning"}))
    assert ex._hedge_after(model) == 10.0  # never measured: give a thinking model some time
    fresh_health.model_stats(model.id).first_ms = 800
    assert ex._hedge_after(model) <= 3.5
    fresh_health.model_stats(model.id).first_ms = 8_000
    assert ex._hedge_after(model) == 20.0
    assert ex._hedge_after(model, "coder") >= 25.0  # building a page is worth the wait


def test_measured_speeds_survive_a_restart():
    before = HealthMonitor()
    quick, hanging = spec("p/quick"), spec("p/hanging")
    before.record_success(quick, 2_000, 900, 80, 400)
    before.record_success(hanging, 90_000, 81_000, 5, 80_000)
    saved = before.export()
    after = HealthMonitor()
    after.restore(saved)
    assert after.first_output(quick) == 400 and after.ttft(quick) == 900
    assert after.ttft(hanging) == 81_000
    old = {"p/quick": {**saved["p/quick"], "at": time.time() - 4 * 86_400}, "p/bad": {"at": "x"}, "p/worse": None}
    stale = HealthMonitor()
    stale.restore(old)
    assert stale.first_output(quick) is None


def test_a_long_silence_demotes_the_model(fresh_health):
    model = spec("p/silent")
    fresh_health.record_slow(model, 5_000)
    assert fresh_health.reliability(model) > 0.9
    fresh_health.record_slow(model, 20_000)
    assert fresh_health.reliability(model) < 0.4


def test_a_used_up_daily_allowance_is_not_asked_again_today():
    adapter = OpenAICompatAdapter.__new__(OpenAICompatAdapter)
    adapter.spec = type("S", (), {"id": "openrouter"})()
    err = adapter._one_model(ProviderError.from_status(429, "Rate limit exceeded: free-models-per-day"))
    assert err.kind == "rate_limit" and 0 < err.retry_after <= 86_400
    err.retry_after = 5_000
    keys = KeyPool()
    keys.set_keys("openrouter", [("k", "k", "secret", "env")])
    key = keys.keys("openrouter")[0]
    assert keys.report_failure(key, err, scope="free") == "quota"  # remembered, also across a restart
    assert not key.usable(free=True) and key.usable()


def test_numbers_sent_as_numbers_are_kept():
    """Cloudflare streams a piece such as 10 as a JSON number; dropping it lost digits from answers."""
    assert [_piece(v) for v in ("a", 10, 0, 0.5, None, True, {"x": 1})] == ["a", "10", "0", "0.5", "", "", ""]


# ------------------------------------------------------------------ a check that corrects
async def _checked(monkeypatch, reply: str):
    model = spec("p/strong")
    monkeypatch.setattr(strategies, "_rank", lambda *a, **k: [Candidate(model, 1.0, {}, {}, "chat", "hard")])

    class Ex:
        async def run(self, req, ranked, **kw):
            assert req.role == "reviser" and "counts a group twice" in req.messages[0]["content"]
            return SimpleNamespace(text=reply, model=model, finish_reason="stop")

    result = strategies.StrategyResult("The answer is 41, because I counted the first group twice by mistake.", model,
                                       verification={"ok": False, "issues": ["counts a group twice"], "model": "B"})
    await strategies._revise(_ctx(), Emitter(), Ex(), result, ["counts a group twice"])
    return result


async def test_a_wrong_answer_is_replaced(monkeypatch):
    result = await _checked(monkeypatch, "The answer is 40. Each group is counted once, so the total is 20 + 20 = 40.")
    assert result.content.startswith("The answer is 40") and result.verification["settled"] == "corrected"


async def test_a_right_answer_stays(monkeypatch):
    result = await _checked(monkeypatch, "KEEP")
    assert result.content.startswith("The answer is 41") and result.verification["settled"] == "kept"
