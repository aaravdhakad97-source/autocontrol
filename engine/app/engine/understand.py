"""Understand the request before answering it, the way a careful person rereads a message first.

In Auto, for websites and for messages that are long or hard to place, a fast model reads the message (with the
recent chat) and writes a short brief: what the user actually wants, the deliverable, the must-haves it implies, and the
assumptions worth stating. The answering models get that brief next to the message (<task_brief>), so a
vague or messy request ("make it better but keep the vibe", Hinglish, a long ramble) still gets aimed at
what the user meant. When the keyword classifier was unsure, the brief can also correct the task type.

A model the user picked works alone, so it doesn't get a brief from another model. If the step fails
or is slow, the answer simply goes ahead without it. Clear messages skip it: the answering model reads them itself,
and every second spent here is a second the user waits.

Requests spoken to the Lumisk app are read too (unless they are plain questions or clear commands), because speech recognition gets words
wrong and people speak in half sentences. When a computer is connected, the reading also decides whether something has to be done there.

Two readers take part: when the first one's provider is busy or slow, a model of another provider starts beside it.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from ..providers.base import GenerateRequest
from ..providers.health import health
from . import router
from .classifier import may_be_job, plain_question, several_parts, small_talk
from .context import ChatContext
from .events import Emitter

SWITCHABLE = {"chat", "code", "debug", "research", "data_analysis", "document", "translation", "other"}
TIMEOUT_S = {"pipeline": 18.0}  # a site takes a minute or two anyway
QUICK_S = 6.0
SECOND_READER_S = 3.0
SPOKEN_S = 6.0  # someone is waiting for a voice to answer; most readings take about two seconds
SPOKEN_SECOND_S = 1.2
CLEAR_WORDS = 8  # a spoken command shorter than this, that the rules recognised, needs no reading
LONG = 400
LANES = 5  # providers asked at most; one that refuses at once costs no time
MUSTS, GUESSES = 12, 3

SYSTEM = """You read a user's message (and the recent conversation) and work out exactly what they want, before another AI answers it. Read between the lines: typos, slang, Hinglish and vague wording are normal. Never answer the request yourself.

Go through the message word by word. Every separate thing they ask for, however small, is one entry in "must": names, numbers, colours, sizes, order, format, language, and anything they do NOT want. Keep their exact names and numbers. Add nothing they didn't say or clearly imply. When they correct an earlier answer, say what was wrong with it. Write goal, must and assumptions in the user's language, in simple words, as if you were telling them ("you", never "the user"). When they want a website, app or game made, the goal and the deliverable are the finished, working thing, never a plan or a structure for it.

Reply with JSON only:
{"intent": "chat|code|debug|research|data_analysis|document|translation|website_build|image|other",
 "goal": "what the user actually wants, in one sentence",
 "deliverable": "the exact output that would satisfy them (format, length, language)",
 "must": ["one requirement each, short, up to 12"],
 "assumptions": ["reasonable assumptions to state if something is unclear, up to 3"],
 "language": "the language to answer in",
 "photos": ["only for website_build: 3 stock photo searches of one or two plain English words that show the subject itself, most specific first, e.g. dog bath, dog, puppy"]}"""


# For a spoken or short command: a short form, because every word of it is time someone waits.
QUICK = """You read a short command and the recent conversation, and work out what the person wants, before another AI does it. Typos, slang, Hinglish, Hindi and half sentences are normal. Never answer or do it yourself.

Reply with one line of JSON only, nothing before or after it:
{"goal": "what they want, in one short sentence, with every name and number they gave", "must": ["only details that aren't in the goal, up to 6, or empty"], "intent": "chat|code|debug|research|data_analysis|document|translation|other", "language": "the language to answer in"}"""

ACT = """

They have a computer connected, and you can have things done on it: open and close apps and websites, search, play, click, type, send, find and change files, change settings. Add to the JSON:
 "do": "computer" when they want something done there (also when they say it in passing or in half a sentence, or go on with something that was just done there), "answer" for a question, a chat, something they tell about their day or other people, or text they want written. Examples: "play something nice", "too loud", "find my notes", "the other one" after a search: computer. "my brother opened a shop", "I'm tired today", "what is gravity": answer."""

SPOKEN = """

The message was spoken and written down by speech recognition: some words may be wrong, joined or cut off, and there may be false starts. Work out what they most likely said from the sound of the words, the conversation and what makes sense ("what sap" is WhatsApp, "you tube" is YouTube). Put this first in the JSON, and write the goal from it, not from the misheard words:
 "heard": "their request in clean words, with misheard words put right (keep their language; never add anything they didn't ask for)"."""

POINTING = """

Words like "it", "that", "the second one", "again" or "the same" point at something in the recent conversation: say in the goal what it is, by its name."""


def needed(ctx: ChatContext) -> bool:
    if ctx.pinned_model or ctx.asked:
        return False
    text = ctx.prompt.strip()
    if ctx.strategy == "agent":  # a spoken job of some length: get the words right first
        return ctx.voice and ctx.pc_job and len(text.split()) >= CLEAR_WORDS
    if ctx.strategy == "single" and ctx.may_act:
        if ctx.after_job and not small_talk(text) and not plain_question(text):
            return True
        if may_be_job(text) or (ctx.voice and len(text.split()) >= 3 and not plain_question(text) and not small_talk(text)):
            return True
    if ctx.voice or ctx.strategy not in ("single", "fusion", "pipeline"):
        return False
    if len(text) < 12:
        return False
    return ctx.strategy == "pipeline" or len(text) > LONG or unsure(ctx) or several_parts(text)


def unsure(ctx: ChatContext) -> bool:
    """The keyword classifier couldn't place the message, so this step may change the task type."""
    return ctx.classification.method != "explicit" and ctx.classification.confidence < 0.6


def decides(ctx: ChatContext) -> bool:
    """This reading may change what kind of task it is, so nothing else can start before it."""
    return unsure(ctx) or (ctx.may_act and ctx.strategy == "single" and needed(ctx))


def parse(text: str) -> dict[str, Any] | None:
    match = re.search(r"\{[\s\S]*\}", text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("goal") else None


def _items(data: dict[str, Any], key: str, limit: int) -> list[str]:
    raw = data.get(key) or []
    return [" ".join(str(x).split())[:200] for x in raw if str(x).strip()][:limit] if isinstance(raw, list) else []


def told(data: dict[str, Any]) -> str:
    """The reading, for the user: shown above what was built, so a misunderstanding is seen at once."""
    if not data.get("goal"):
        return ""
    lines = [f"**What I understood:** {' '.join(str(data['goal']).split())[:300]}", *(f"- {m}" for m in _items(data, "must", MUSTS))]
    guesses = [g.rstrip(" .;") for g in _items(data, "assumptions", GUESSES)]
    if guesses:
        lines.append("\n**What I assumed:** " + "; ".join(guesses) + ". Tell me if something should be different.")
    return "\n".join(lines)


def brief_text(data: dict[str, Any]) -> str:
    lines = [f"Goal: {str(data.get('goal', '')).strip()[:300]}"]
    if str(data.get("heard") or "").strip():
        lines.append(f"They spoke, and most likely said: {' '.join(str(data['heard']).split())[:1_000]}")
    if data.get("deliverable"):
        lines.append(f"Deliverable: {str(data['deliverable']).strip()[:300]}")
    must = _items(data, "must", MUSTS)
    if must:
        lines.append("Must have, every one of these (check them one by one before you finish):")
        lines += [f"{n}. {m}" for n, m in enumerate(must, 1)]
    assumptions = _items(data, "assumptions", GUESSES)
    if assumptions:
        lines.append("Assume (say so briefly): " + "; ".join(assumptions))
    if data.get("language"):
        lines.append(f"Answer in: {str(data['language']).strip()[:40]}")
    return "\n".join(lines)


async def _first_reading(ex: Any, req: GenerateRequest, ranked: list[router.Candidate], join_s: float) -> dict[str, Any] | None:
    """One provider's models at a time, the next provider joining when nothing has come back yet. The first usable reading wins."""
    lanes: dict[str, list[router.Candidate]] = {}
    for cand in ranked:
        lanes.setdefault(cand.model.provider_id, []).append(cand)
    waiting = [models[:3] for models in list(lanes.values())[:LANES]]

    async def one(models: list[router.Candidate]) -> dict[str, Any] | None:
        res = await ex.run(req, models, lane="understand", stream=False, announce=False, max_attempts=2)
        return parse(res.text)

    reading: set[asyncio.Task[Any]] = set()
    try:
        while waiting or reading:
            if waiting:
                reading.add(asyncio.create_task(one(waiting.pop(0))))
            done, reading = await asyncio.wait(reading, timeout=join_s if waiting else None,
                                               return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if task.exception() is None and task.result() is not None:
                    return task.result()
        return None
    finally:
        for task in reading:
            task.cancel()
        await asyncio.gather(*reading, return_exceptions=True)


async def run(ctx: ChatContext, em: Emitter, ex: Any) -> None:
    """Fill ctx.task_brief (and maybe correct the intent). Never raises."""
    if not needed(ctx):
        return
    ranked = router.rank("chat", "easy", ctx.tiers, ctx.weights, role="enhancer",
                         input_tokens=min(ctx.input_tokens(), 6_000), output_tokens=300)
    ranked = [c for c in ranked if not c.model.is_local and not c.model.is_mock]
    # Those that have been answering, then quick ones: a model that thinks before it speaks is still thinking when the time is up.
    # When someone is waiting, only a model that has answered before is worth asking first.
    quick = ctx.voice or ctx.may_act
    ranked = sorted(ranked[:40 if quick else 24], key=lambda c: (
                                                c.model.id in router.KEPT_FOR_HEARING, health.reliability(c.model) < 0.8,
                                                quick and health.model_stats(c.model.id).ttft_ms is None,
                                                "reasoning" in c.model.capabilities, health.ttft(c.model)))
    if not ranked:
        return
    em.step("understanding", "Reading your request carefully…")
    recent = [m for m in ctx.history[-6 if quick else -4:] if m.get("role") in ("user", "assistant")]
    convo = "\n".join(f"{m['role']}: {str(m.get('content') or '')[:600]}" for m in recent)
    content = (f"## Recent conversation\n{convo}\n\n" if convo else "") + f"## New message\n{ctx.request_text()[:6_000]}"
    system = (QUICK if quick else SYSTEM) + (ACT if ctx.may_act else "") + (SPOKEN if ctx.voice else "") + (POINTING if recent else "")
    req = GenerateRequest(messages=[{"role": "user", "content": content}], system=system, max_tokens=500 if quick else 1_400,
                          temperature=0.1, difficulty="easy", intent="chat", role="understand", metadata={})
    try:
        data = await asyncio.wait_for(_first_reading(ex, req, ranked, SPOKEN_SECOND_S if quick else SECOND_READER_S),
                                      timeout=SPOKEN_S if quick else TIMEOUT_S.get(ctx.strategy, QUICK_S))
    except Exception:  # noqa: BLE001 - optional step: the answer goes ahead without it
        return
    if data is None:
        return
    ctx.understood = data
    ctx.task_brief = brief_text(data)
    photos = data.get("photos")
    if isinstance(photos, list):
        ctx.photo_queries = [str(q)[:60] for q in photos if str(q).strip()][:3]
    if ctx.may_act and ctx.strategy == "single" and str(data.get("do") or "").strip().lower() == "computer":
        ctx.strategy, ctx.pc_job = "agent", True
        ctx.budget_s = ctx.act_budget_s or ctx.budget_s
        ctx.classification.signals = ["something to do on your computer", *ctx.classification.signals][:4]
    intent = str(data.get("intent") or "")
    if (ctx.classification.method != "explicit" and ctx.classification.confidence < 0.6 and ctx.strategy == "single"
            and intent in SWITCHABLE and intent != ctx.intent):
        ctx.classification.signals = [f"re-read as {intent}", *ctx.classification.signals][:4]
        ctx.classification.intent = intent
    em.emit("brief", goal=str(data.get("goal", ""))[:300], intent=ctx.intent)
