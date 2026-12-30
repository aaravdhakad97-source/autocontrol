"""A few words are enough: jobs are told from talk wherever the instruction stands in the message, spoken requests are read
with the conversation in mind, and an old picture of the screen doesn't get in the way of a new request."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.engine import pipeline, understand
from app.engine.classifier import about_picture, classify, may_be_job, plain_question, wants_action, wants_computer
from app.engine.context import VOICE_NOTE, ChatContext
from app.engine.events import Emitter
from app.plans import PLANS
from app.providers.base import ModelSpec, ProviderError
from app.providers.health import HealthMonitor


@pytest.mark.parametrize("text", [
    "youtube kholo", "chrome khol do", "whatsapp band karo", "spotify chala do", "notepad open karo", "यूट्यूब खोलो", "क्रोम बंद करो",
    "open youtube", "put on some music on youtube",
])
def test_apps_are_opened_in_hindi_and_hinglish_too(text):
    assert wants_computer(text)


@pytest.mark.parametrize("text", [
    "I was talking to Riya. Okay so now open the second one", "it's too loud, turn it down", "I'm bored, play something nice",
    "ok good. now close it and go back", "I want you to just search for cheap flights", "gaana chala do", "isko band karo",
    "my friend is waiting, so send him the address", "let's go to the next page",
])
def test_a_job_is_seen_wherever_it_stands(text):
    assert may_be_job(text)


@pytest.mark.parametrize("text", [
    "what is the capital of France", "tell me a joke", "how do I open a bank account?", "I had a long day today", "thank you",
    "why is the sky blue", "who won the match yesterday", "write a python script to rename files",
])
def test_talk_is_not_a_job(text):
    assert not may_be_job(text) and not wants_action(text)


def test_plain_questions_are_answered_straight_away():
    assert plain_question("what is the capital of France") and plain_question("Who is Virat Kohli?")
    assert not plain_question("can you close it") and not plain_question("the second one")


def test_an_old_picture_is_only_sent_again_when_it_is_asked_about():
    for text in ("what colour is the car in the picture?", "and what does it say?", "what's that on the left?", "read this again"):
        assert about_picture(text), text
    for text in ("open youtube", "I'm bored, play something nice", "what is the capital of France", "make a website for my gym",
                 "okay now let's talk about my exam. I have maths on Monday and it is hard. Can you plan my week so that I finish it?"):
        assert not about_picture(text), text


def context(text: str, **more) -> ChatContext:
    ctx = ChatContext(task_id="t", user_id="u", is_guest=False, is_admin=False, plan=PLANS["mini"], conversation_id="c", user_message_id="m",
                      prompt=text, history=[], attachments=[], classification=classify(text), strategy="single",
                      tiers=frozenset({"free"}), weights={})
    for key, value in more.items():
        setattr(ctx, key, value)
    return ctx


def test_spoken_requests_are_read_first_but_questions_are_not_kept_waiting():
    assert understand.needed(context("the second one please", voice=True, may_act=True))
    assert understand.needed(context("I'm bored, play something nice", may_act=True))  # typed, with a computer connected
    assert not understand.needed(context("what is the capital of France", voice=True, may_act=True))
    assert not understand.needed(context("tell me about Pune", voice=True))  # voice chat on the website, nothing to act on
    assert not understand.needed(context("open youtube", voice=True, strategy="agent", pc_job=True))  # clear: no reading
    assert understand.needed(context("open youtube and search for that song we talked about yesterday evening", voice=True,
                                     strategy="agent", pc_job=True))
    assert not understand.needed(context("I'm bored, play something nice", may_act=True, pinned_model="x/y"))


class Reader:
    """Stands in for the models: always gives this reading."""

    def __init__(self, reading: dict | None):
        self.reading, self.asked = reading, []

    async def run(self, req, ranked, **_):
        self.asked.append(req)
        if self.reading is None:
            raise RuntimeError("no model")
        return SimpleNamespace(text=json.dumps(self.reading))


@pytest.fixture
def a_model(monkeypatch):
    model = ModelSpec(id="pa/quick", provider_id="pa", api_name="quick", display_name="Quick", quality={"chat": 0.8})
    monkeypatch.setattr(understand.router, "rank", lambda *_, **__: [SimpleNamespace(model=model)])


async def test_the_reading_turns_talk_into_a_job_and_puts_misheard_words_right(a_model):
    ctx = context("play the sun from yesterday", voice=True, may_act=True, act_budget_s=600.0)
    ctx.history = [{"role": "user", "content": "find Kesariya song"}, {"role": "assistant", "content": "Found it."}]
    reader = Reader({"goal": "Play the song Kesariya", "do": "computer", "heard": "play the song from yesterday", "must": ["Kesariya"]})
    await understand.run(ctx, Emitter(), reader)
    assert ctx.strategy == "agent" and ctx.pc_job and ctx.budget_s == 600.0
    assert "play the song from yesterday" in ctx.task_brief and ctx.prompt == "play the sun from yesterday"
    asked = reader.asked[0]
    assert "speech recognition" in asked.system and "Kesariya" in asked.messages[0]["content"]


async def test_the_reading_never_acts_where_nothing_may_be_done(a_model):
    ctx = context("I'm bored, play something nice", voice=True)
    ctx.classification.confidence = 0.4
    await understand.run(ctx, Emitter(), Reader({"goal": "Play music", "do": "computer"}))
    assert ctx.strategy == "single" and not ctx.pc_job
    talk = context("I told him to send the file, funny right", voice=True, may_act=True)
    await understand.run(talk, Emitter(), Reader({"goal": "Share a story", "do": "answer"}))
    assert talk.strategy == "single"


async def test_without_a_reading_the_answer_goes_ahead(a_model):
    ctx = context("I'm bored, play something nice", voice=True, may_act=True)
    await asyncio.wait_for(understand.run(ctx, Emitter(), Reader(None)), 5)
    assert ctx.strategy == "single" and ctx.task_brief == ""


def test_a_switch_to_a_job_waits_for_the_reading():
    assert understand.decides(context("I'm bored, play something nice", may_act=True))
    assert not understand.decides(context("tell me about Pune"))


def test_the_answering_model_knows_words_can_be_misheard():
    assert "speech recognition" in VOICE_NOTE
    assert pipeline.understand is understand


def test_a_model_that_stays_busy_rests_longer(monkeypatch):
    from app.providers import health as module

    clock = SimpleNamespace(now=1_000.0)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock.now, time=lambda: clock.now))
    h = HealthMonitor()
    m = ModelSpec(id="pa/x", provider_id="pa", api_name="x", display_name="X", quality={"chat": 0.8})
    rests = []
    for _ in range(4):
        h.record_failure(m, ProviderError("model_busy", "busy", status=503))
        rests.append(h.model_stats(m.id).paused_until - clock.now)
        clock.now += rests[-1]
    assert rests == [180.0, 360.0, 600.0, 600.0]
    h.record_success(m, 100, 50, 10)
    h.record_failure(m, ProviderError("model_busy", "busy", status=503))
    assert h.model_stats(m.id).paused_until - clock.now == 180.0


async def test_what_the_app_sends_is_set_up_for_reading(client, monkeypatch):
    """From the app's request to the point where the work starts: only the start of the work itself is replaced."""
    from app import credits
    from app.models import Message
    from app.db import SessionLocal
    from app.routes import chat as route
    from test_app import paired_app

    seen: list[ChatContext] = []

    def start(ctx, em):
        seen.append(ctx)
        em.close()

    monkeypatch.setattr(route.pipeline, "start", start)
    headers, user_id, _ = await paired_app(client, "short-commands@example.com")

    async def say(text, **more):
        r = await client.post("/chat", headers=headers, json={"message": text, "voice": True, "hands_free": True} | more)
        assert r.status_code == 200, r.text
        return seen[-1]

    async with SessionLocal() as session:  # the work never starts here, so what it holds never comes back
        await credits.grant(session, user_id, 500, "test", idem_key="short-commands")
        await session.commit()
    assert not (await say("I'm bored, play something nice")).may_act  # the laptop isn't connected
    await client.get("/devices/link/poll?wait=0", headers={"x-device-token": headers["X-Device-Token"]})
    ctx = await say("I'm bored, play something nice")
    assert ctx.may_act and ctx.strategy == "single" and not ctx.after_job and ctx.act_budget_s > 0
    assert (await say("youtube kholo")).strategy == "agent"
    assert not (await say("I'm bored, play something nice", mode="chat")).may_act  # only asked to write something
    async with SessionLocal() as session:
        session.add(Message(conversation_id=ctx.conversation_id, role="assistant", content="Done.", meta={"strategy": "agent"}))
        await session.commit()
    assert (await say("the second one", conversation_id=ctx.conversation_id)).after_job


async def test_a_model_that_has_answered_before_is_asked_first(monkeypatch):
    """What the live check showed: accounts without credit were asked first, and the time was gone."""
    new, proven = (ModelSpec(id=f"{p}/m", provider_id=p, api_name="m", display_name=p, quality={"chat": 0.8}, ttft_ms=ms)
                   for p, ms in (("nocredit", 100), ("proven", 900)))
    monkeypatch.setattr(understand.router, "rank", lambda *_, **__: [SimpleNamespace(model=m) for m in (new, proven)])
    monkeypatch.setitem(understand.health.models, "proven/m", type(understand.health.model_stats("proven/m"))(ttft_ms=900.0))
    first: list[str] = []

    class Fake:
        async def run(self, req, ranked, **_):
            first.append(ranked[0].model.id)
            return SimpleNamespace(text='{"goal": "Play music", "do": "computer"}')

    ctx = context("I'm bored, play something nice", voice=True, may_act=True)
    await understand.run(ctx, Emitter(), Fake())
    assert first == ["proven/m"] and ctx.strategy == "agent"
