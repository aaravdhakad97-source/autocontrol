"""Understanding a command: ask before building something vague, keep every detail, and use a model that is up to it."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.engine import prompts, router, understand
from app.engine.classifier import answers_questions, classify, needs_details, several_parts, tidy
from app.engine.context import ChatContext
from app.engine.events import Emitter
from app.plans import PLANS
from app.providers import profiles
from app.providers.base import ModelSpec
from app.providers.catalog import CLOUD_BY_ID, q


# ------------------------------------------------------------------ is there enough to build from?
@pytest.mark.parametrize("text", [
    "let's build website", "Let's build a website", "make a website", "build me a nice modern website please", "I want an app",
    "create a landing page", "website banao", "mujhe ek website bana do", "build a portfolio website", "can you make a game for me",
    "make a website for my business", "build a dark blue website", "मुझे एक website बना दो", "lets biuld website", "create a webiste", "app banao", "make me an android app",
])
def test_a_vague_build_needs_details(text):
    assert needs_details(text)


@pytest.mark.parametrize("text", [
    "Build a website for my gym", "website for a school", "a website for a builder", "bakery website banao", "मेरी बेकरी के लिए website बनाओ", "make a stopwatch",
    "Build a landing page for a bike repair shop", "Build me a website for my bakery called Crumbs", "make me a habit tracker",
    "build a snake game", "create an expense tracker dashboard", "make a calculator app",
    "build a fitness app for me that reminder me and also help in my workouts", "make any website, you decide",
    "just build a random website", "build a website https://example.com/brief",
])
def test_a_clear_build_goes_ahead(text):
    assert not needs_details(text)


@pytest.mark.parametrize("text", [
    "let's build website", "lets biuld website", "create a webiste", "website", "a website for my bakery", "app banao", "ek website banao",
    "mere gym ke liye website bana do", "game banao cricket ka", "cricket ka game bana do", "मेरी बेकरी के लिए website बना दो",
    "make a website that shows how to cook", "I need a landing page for my course", "can you make a website for my school?",
    "What I want is a website for my shop", "make me an app that teaches kids how to count",
])
def test_asking_for_something_to_be_made(text):
    assert classify(text).intent == "website_build"


@pytest.mark.parametrize("text", [
    "how do I make a website?", "what is a landing page?", "my website is slow", "website kaise banaye", "make my website faster",
    "is wordpress a good website builder?", "I saw a nice website yesterday", "write the about text for my website",
    "tell me how to build an app", "which website is best for free fonts?", "how much does a website cost?", "give me ideas for an app",
])
def test_talking_about_a_website_does_not_build_one(text):
    assert classify(text).intent != "website_build"


def test_real_words_are_not_taken_for_typos():
    for text in ("I built a house", "write a resign letter", "bake a cake", "take the lake road"):
        assert tidy(text) == text


def test_what_counts_as_an_answer_to_the_questions():
    for text in ("a bakery in Pune, warm colours", "you decide", "1. portfolio 2. students 3. dark", "yes"):
        assert answers_questions(text) == "answer"
    assert answers_questions("what do you suggest?") == "question"
    for text in ("never mind", "cancel", "leave it", "open youtube"):
        assert answers_questions(text) == "other"


def test_requests_with_several_parts_are_read_first():
    assert several_parts("write a mail to my teacher, say I am sick, keep it short and add my roll number 12")
    assert not several_parts("Write a Python function that merges overlapping intervals and returns them sorted")
    assert not several_parts("What is the capital of Australia?")


# ------------------------------------------------------------------ the conversation
async def _chat(client, **body):
    async with client.stream("POST", "/chat", json=body) as res:
        raw = (await res.aread()).decode()
        assert res.status_code == 200, raw
    events = []
    for block in raw.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


def _of(events, name):
    return next(data for kind, data in events if kind == name)


async def _signup(client, email):
    res = await client.post("/auth/signup", json={"email": email, "password": "understand-me-1", "name": "Test"})
    assert res.status_code in (200, 201), res.text


async def test_it_asks_first_and_builds_after_the_answer(client):
    await _signup(client, "asks-first@example.com")
    first = await _chat(client, message="let's build website")
    meta, done = _of(first, "meta"), _of(first, "done")
    assert meta["strategy"] == "single" and "artifact" not in done["meta"]
    assert done["meta"]["asked"]["kind"] == "website" and done["credits_charged"] < 20
    chat = meta["conversation_id"]

    side = await _chat(client, message="what do you suggest?", conversation_id=chat)  # still waiting for the answer
    assert _of(side, "meta")["strategy"] == "single" and _of(side, "done")["meta"]["asked"]["request"] == "let's build website"

    second = await _chat(client, message="a bakery called Crumbs in Pune, warm colours", conversation_id=chat)
    assert _of(second, "meta")["strategy"] == "pipeline"
    built = _of(second, "done")["meta"]
    assert built["artifact"]["type"] == "website" and "asked" not in built


async def test_changing_the_subject_does_not_build(client):
    await _signup(client, "changed-mind@example.com")
    chat = _of(await _chat(client, message="make a website"), "meta")["conversation_id"]
    after = await _chat(client, message="never mind", conversation_id=chat)
    assert _of(after, "meta")["strategy"] == "single" and "asked" not in _of(after, "done")["meta"]


async def test_details_given_earlier_in_the_chat_count(client):
    await _signup(client, "told-before@example.com")
    chat = _of(await _chat(client, message="I run a small bakery called Crumbs in Pune and sell sourdough and cakes on weekends"),
               "meta")["conversation_id"]
    assert _of(await _chat(client, message="now build the website", conversation_id=chat), "meta")["strategy"] == "pipeline"


# ------------------------------------------------------------------ the reading step
def _model(mid: str, **kw) -> ModelSpec:
    return ModelSpec(id=mid, provider_id=mid.split("/")[0], api_name=mid, display_name=mid, quality=q(kw.pop("quality", 0.8)), **kw)


def _ctx(prompt: str) -> ChatContext:
    return ChatContext(
        task_id="t1", user_id="u1", is_guest=False, is_admin=False, plan=PLANS["free"], conversation_id="c1", user_message_id="m1",
        prompt=prompt, history=[], attachments=[], classification=classify(prompt), strategy="pipeline", tiers=frozenset({"free"}),
        weights={"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15})


async def test_a_busy_provider_does_not_stop_the_reading(monkeypatch):
    """What happened on 24 December: one provider was busy, time ran out, and the site was built from a guess."""
    monkeypatch.setattr(understand, "SECOND_READER_S", 0.05)
    slow, good = _model("busy/one"), _model("other/two")
    monkeypatch.setattr(router, "rank", lambda *a, **k: [router.Candidate(m, 1.0, {}, {}, "chat", "easy") for m in (slow, good)])

    class Fake:
        async def run(self, req, ranked, **kw):
            if ranked[0].model is slow:
                await asyncio.sleep(30)
            return SimpleNamespace(text=json.dumps({"goal": "A bakery site", "must": [f"detail {n}" for n in range(1, 9)]}))

    ctx = _ctx("Build a site for my bakery Crumbs with eight things on it")
    await asyncio.wait_for(understand.run(ctx, Emitter(), Fake()), 5)
    assert "A bakery site" in ctx.task_brief and "detail 8" in ctx.task_brief
    assert ctx.understood["must"][-1] == "detail 8"


def test_what_was_understood_is_told_with_the_result():
    text = understand.told({"goal": "A bakery site", "must": ["warm colours", "WhatsApp button"], "assumptions": ["You want one page.", "English."]})
    assert "A bakery site" in text and "- WhatsApp button" in text and "You want one page; English. Tell me" in text
    assert understand.told({}) == ""


def test_builders_never_stop_to_ask():
    assert "ask up to three short questions" in prompts.system_prompt("chat")
    assert "ask up to three short questions" not in prompts.system_prompt("website_build", role="coder")


# ------------------------------------------------------------------ the right model
def _listed(name: str, price_in: float, price_out: float) -> ModelSpec:
    item = {"id": name, "context_length": 1_000_000, "pricing": {"prompt": str(price_in / 1e6), "completion": str(price_out / 1e6)}}
    return profiles.build_discovered(CLOUD_BY_ID["openrouter"], item, profiles.match(name))


def test_the_newest_strong_models_are_known():
    for name in ("anthropic/claude-fable-5.2", "openai/gpt-6.3-astra"):
        model = _listed(name, 8, 40)
        assert model.q("code") >= 0.97 and model.tier == "frontier"
    assert _listed("openai/gpt-6.2-sol", 2, 10).tier == "premium"
    assert profiles.match("openai/gpt-6-luna")["q"] < profiles.match("openai/gpt-6.2-sol")["q"]
    assert profiles.match("google/gemini-4-carbon") is not None


def test_small_models_are_not_rated_like_big_ones():
    small = profiles.match("nvidia/nemotron-3.5-lightning:free")["q"]
    assert small <= 0.72 < profiles.match("nvidia/nemotron-3-ultra-550b-a55b:free")["q"]


def test_real_work_goes_to_the_best_model_the_plan_allows(fresh_health):
    best = _listed("anthropic/claude-fable-5.2", 8, 40)
    free = _listed("z-ai/glm-5.3:free", 0, 0)
    weights = {"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15}

    def first(difficulty, tiers, role="main"):
        return router.rank("chat", difficulty, tiers, weights, role=role, models=[free, best])[0].model

    everything = {"free", "premium", "frontier"}
    assert first("medium", everything) is best and first("hard", everything, "coder") is best
    assert first("easy", everything) is free  # "hi" doesn't need it
    assert first("hard", {"free"}) is free  # the plan decides who may use it
