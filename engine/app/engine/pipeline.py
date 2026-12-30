"""Runs one chat request end to end in its own asyncio task.

classify (already done by the route) -> strategy -> verify -> settle credits ->
save the assistant message, routing log and usage events -> `done` event.
Stop (POST /chat/stop/{task_id}) cancels the task: whatever was generated so far is
kept and billed for what it actually used. Failures refund the reservation in full.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update

from .. import credits
from ..config import settings
from ..db import IS_SQLITE, SessionLocal
from ..models import Conversation, Message, RoutingLog, Task, UsageEvent, User, uid, utcnow
from ..plans import allowance, credits_for, credits_for_partial
from ..providers.registry import registry
from ..spend import guard as spend_guard
from . import addons, plugins, understand
from .context import ChatContext
from .events import Emitter
from .executor import AllModelsFailed, Executor, model_public
from .line import TooBusy, line
from .router import NoModelAvailable
from .strategies import (
    STRATEGIES, STRATEGY_LABEL, StrategyResult, check_code, describe_images, needs_image_notes, verify,
)

log = logging.getLogger("engine.pipeline")

# task_id -> (running job, user id), so Stop can cancel it and per-user concurrency is capped.
RUNNING: dict[str, tuple[asyncio.Task[Any], str]] = {}


def start(ctx: ChatContext, em: Emitter) -> asyncio.Task[Any]:
    task = asyncio.create_task(run(ctx, em))
    RUNNING[ctx.task_id] = (task, ctx.user_id)
    task.add_done_callback(lambda _t: RUNNING.pop(ctx.task_id, None))
    if settings.hosted:
        watch = asyncio.create_task(_watch_for_stop(ctx.task_id, task))
        _WATCHES.add(watch)
        watch.add_done_callback(_WATCHES.discard)
    return task


STOP_LOOK_S = 2.0
_WATCHES: set[asyncio.Task[Any]] = set()


async def ask_to_stop(task_id: str, user_id: str) -> bool:
    """Stop pressed, but the job runs in another engine: leave it a note in the database."""
    async with SessionLocal() as session:
        done = await session.execute(update(Task).where(Task.id == task_id, Task.user_id == user_id, Task.status == "running")
                                     .values(status="stopping"))
        await session.commit()
    return bool(done.rowcount)


async def _watch_for_stop(task_id: str, job: asyncio.Task[Any]) -> None:
    while not job.done():
        await asyncio.wait({job}, timeout=STOP_LOOK_S)
        if job.done():
            return
        try:
            async with SessionLocal() as session:
                status = await session.scalar(select(Task.status).where(Task.id == task_id))
        except Exception:  # noqa: BLE001 - a missed look is fine: the next one comes in two seconds
            continue
        if status == "stopping":
            job.cancel()
            return


def running_for(user_id: str) -> int:
    return sum(1 for _, owner in RUNNING.values() if owner == user_id)


async def running_everywhere(session: Any, user_id: str) -> int:
    """How many requests this person has running, online also those another engine is working on."""
    if not settings.hosted:
        return running_for(user_id)
    recent = utcnow() - timedelta(seconds=(settings.max_run_s or 270) + 30)
    return int(await session.scalar(select(func.count()).select_from(Task).where(
        Task.user_id == user_id, Task.status == "running", Task.started_at > recent)) or 0)


async def close_interrupted() -> int:
    """At start-up: requests that were running when the engine stopped will never finish. Close them and give their
    credits back; otherwise they show as running, and hold credits, forever."""
    async with SessionLocal() as session:
        query = select(Task).where(Task.status.in_(("running", "stopping")))
        if not IS_SQLITE:  # a shared database: another engine may be working on the recent ones
            query = query.where(Task.started_at < utcnow() - timedelta(hours=1))
        stuck = list((await session.scalars(query)).all())
        for task in stuck:
            await credits.refund(session, task.user_id, task.id, task.credits_reserved or 0)
            task.status, task.error, task.finished_at = "failed", "interrupted", utcnow()
        await session.commit()
    return len(stuck)


async def _prepare(ctx: ChatContext, em: Emitter, ex: Executor) -> None:
    """Skills, attached repos, tools and image notes."""
    await addons.prepare(ctx, em)
    if ctx.plugins:
        await plugins.gather(ctx, em, registry.http)
    if needs_image_notes(ctx):
        await describe_images(ctx, em, ex)


async def run(ctx: ChatContext, em: Emitter) -> None:
    ex = Executor(ctx, em)
    result: StrategyResult | None = None
    error: tuple[str, str, bool] | None = None
    working = False
    try:
        waited = await line.enter(ctx.plan.priority, em)
        working = True
        if not settings.max_run_s:  # the time in line isn't taken from the time to work (online, the host's limit is firm)
            ctx.started += waited
        em.emit("routing", stage="classified", **ctx.classification.public())
        count = len(registry.available_models())
        em.step("routing", f"Looks like {ctx.classification.label} ({ctx.difficulty}). Scoring {count} models…")
        # Everything the answer needs is gathered side by side. Only a message nobody could place yet waits for
        # the reading step first, because that decides which skills and tools fit.
        reading = understand.run(ctx, em, ex)
        if understand.decides(ctx):
            await reading
            await _prepare(ctx, em, ex)
        else:
            await asyncio.gather(reading, _prepare(ctx, em, ex))
        result = await STRATEGIES[ctx.strategy](ctx, em, ex)
        if ctx.strategy == "pipeline" and result.artifact and (said := understand.told(ctx.understood)):
            result.content = f"{said}\n\n{result.content}"
        if result.refusal:
            if not result.content.strip():
                result.content = "I can't help with that request."
            ctx.notes.append("The model declined this request. Refusals are never re-sent to other providers.")
        if result.finish_reason == "length":
            ctx.notes.append("The answer hit the length limit for your plan.")
        else:  # a cut-off answer ends mid-block; that's the length limit, not a syntax error
            await check_code(ctx, em, ex, result)
        await verify(ctx, em, ex, result)
    except asyncio.CancelledError:
        ctx.stopped = True
        partial = em.lane_text("main")
        if partial.strip():
            primary = registry.models.get(ctx.models_used[-1]) if ctx.models_used else None
            result = StrategyResult(partial, primary, "stopped early")
        finisher = asyncio.ensure_future(_finalize(ctx, em, result, None))
        try:
            await asyncio.shield(finisher)
        except asyncio.CancelledError:
            pass
        em.close()
        raise
    except TooBusy:
        error = ("busy", "Lumisk is very busy right now and couldn't start this. You weren't charged. Please try again in a minute.", True)
    except NoModelAvailable as exc:
        error = (exc.code, exc.message, exc.code in ("no_model", "model_unavailable"))
    except AllModelsFailed as exc:
        error = failure_message(ctx, exc)
    except Exception:
        log.exception("Pipeline crashed for task %s", ctx.task_id)
        error = ("internal", "Something went wrong on our side. You weren't charged.", True)
    finally:
        if working:
            line.leave()
    if error and ctx.is_admin and error[0] in ("no_model", "all_failed", "limits_reached"):
        problems = registry.key_problems()  # admins get the actual reason; everyone else the generic one
        if problems:
            error = (error[0], f"{error[1]} Admin: {'; '.join(problems)}. See Admin → Providers.", error[2])
    try:
        await _finalize(ctx, em, result, error)
    finally:
        em.close()


PICK_AUTO_CODES = frozenset({"model_failed", "model_unavailable", "model_cant_see"})
LIMIT_ERRORS = frozenset({"model_quota", "payment", "unaffordable", "rate_limit"})
PASSING_ERRORS = frozenset({"server", "timeout", "network", "rate_limit", "unknown"})


def failure_message(ctx: ChatContext, exc: AllModelsFailed) -> tuple[str, str, bool]:
    """(code, message, retryable) when no model produced an answer. A picked model gets its own name and
    the real reason; Auto has already been through every model that could take the request."""
    model = registry.models.get(ctx.pinned_model or "") if ctx.pinned_model else None
    if model is not None:
        err = exc.last_error
        problem = registry.provider_problem(model.provider_id, free=model.is_free)
        if problem:
            why = f"{model.display_name} couldn't answer because {registry.provider_name(model.provider_id)} {problem}."
        elif err is not None:
            why = f"{model.display_name} {err.predicate}, so it couldn't answer."
        else:
            why = f"{model.display_name} couldn't answer this time."
        passing = not problem and (err is None or err.kind in PASSING_ERRORS)
        advice = "Try again in a moment, pick another model, or choose Auto." if passing else "Pick another model, or choose Auto."
        return ("model_failed", f"{why} You weren't charged. {advice}", passing)
    tried = len({m.id for m, _ in exc.failures})
    if exc.failures and all(err.kind == "network" for _, err in exc.failures):
        return ("all_failed", "I couldn't reach any model: the internet connection isn't working right now. "
                              "You weren't charged. Try again when it's back.", True)
    if exc.failures and all(err.kind in LIMIT_ERRORS for _, err in exc.failures):
        return ("limits_reached", "The free limits of the connected AI models are used up for now, so nobody could answer. You weren't charged. "
                                  "Most of them start again within a day. To go on right away, add credit or another model's key"
                                  + (" in Admin, Providers." if ctx.is_admin else "."), True)
    attempts = f" after trying {tried} models" if tried > 1 else ""
    skipped = (f" {ctx.local_skipped} wasn't loaded because this computer is low on free memory."
               if ctx.local_skipped else "")
    if not exc.failures and exc.last_error is None:  # nobody could even be asked
        return ("limits_reached", "Every connected AI model is resting right now: its free limit is used up or it is too busy."
                                  f"{skipped} You weren't charged. Please try again in a few minutes.", True)
    return ("all_failed", f"No model could finish this answer{attempts}.{skipped} You weren't charged; please try again.", True)


def _message_meta(ctx: ChatContext, em: Emitter, result: StrategyResult, charged: int, duration_ms: int) -> dict[str, Any]:
    names = [registry.models[m].display_name if m in registry.models else m for m in ctx.models_used]
    meta: dict[str, Any] = {
        "model": model_public(result.model) if result.model else None,
        "models": names,
        "intent": ctx.intent,
        "intent_label": ctx.classification.label,
        "difficulty": ctx.difficulty,
        "confidence": round(ctx.classification.confidence, 2),
        "method": ctx.classification.method,
        "signals": ctx.classification.signals[:4],
        "strategy": ctx.strategy,
        "strategy_label": STRATEGY_LABEL.get(ctx.strategy, ctx.strategy),
        "reason": result.reason,
        "credits": charged,
        "duration_ms": duration_ms,
        "routing_ms": ctx.routing_ms,
        "candidates": ctx.candidates,
        "weights": ctx.weights,
        "fallbacks": ctx.fallbacks,
        "notes": ctx.notes,
        "sources": ctx.sources[:12],
        "tools": sorted(set(ctx.tools_used)),
        "trace": em.trace[-40:],
        "artifact": result.artifact,
        "lanes": result.lanes,
        "images": result.images,
        "team": result.team or None,
        "verification": result.verification,
        "code_check": result.code_check,
        "agent": result.agent,
        "thinking": result.thinking.strip()[-6_000:] or None,
        "thinking_ms": result.thinking_ms,
        "skills": ctx.skills_used or None,
        "brief": ctx.task_brief or None,
        "asked": ctx.asked,
        "auto_team": ctx.auto_team and ctx.strategy == "fusion" or None,
        "stopped": ctx.stopped or None,
        "refusal": result.refusal or None,
        "simulated": bool(result.model and result.model.is_mock) or None,
    }
    return {k: v for k, v in meta.items() if v not in (None, [], {})}


async def _finalize(ctx: ChatContext, em: Emitter, result: StrategyResult | None, error: tuple[str, str, bool] | None) -> None:
    duration_ms = em.elapsed_ms()
    has_answer = result is not None and bool(result.content.strip())
    cost = ctx.cost_usd()
    charged = 0
    message_id: str | None = None
    meta: dict[str, Any] | None = None
    try:
        async with SessionLocal() as session:
            # 1) Billing: settle to real cost, or refund.
            if ctx.is_guest:
                if not has_answer:  # give the free try back
                    await session.execute(
                        update(User).where(User.id == ctx.user_id).values(trial_remaining=User.trial_remaining + 1)
                    )
            elif has_answer or (ctx.stopped and cost > 0):
                actual = credits_for_partial(cost) if ctx.stopped else credits_for(cost, ctx.intent, ctx.strategy)
                charged = await credits.settle(session, ctx.user_id, ctx.task_id, ctx.reserved, actual)
            else:
                await credits.refund(session, ctx.user_id, ctx.task_id, ctx.reserved)

            # 2) The assistant message.
            if has_answer and result is not None:
                meta = _message_meta(ctx, em, result, charged, duration_ms)
                message_id = uid()
                session.add(Message(id=message_id, conversation_id=ctx.conversation_id, role="assistant",
                                    content=result.content, meta=meta))
                await session.execute(
                    update(Conversation).where(Conversation.id == ctx.conversation_id).values(updated_at=utcnow())
                )

            # 3) Task, routing log, usage events.
            task = await session.get(Task, ctx.task_id)
            if task is not None:
                task.status = "stopped" if ctx.stopped else ("done" if has_answer else "failed")
                task.strategy = ctx.strategy
                task.credits_charged = charged
                task.cost_usd = round(cost, 6)
                task.error = error[0] if error and not has_answer else None
                task.finished_at = utcnow()
            reason = result.reason if result else (error[1] if error else "")
            session.add(RoutingLog(
                task_id=ctx.task_id, user_id=ctx.user_id, intent=ctx.intent, difficulty=ctx.difficulty,
                confidence=round(ctx.classification.confidence, 3), method=ctx.classification.method,
                strategy=ctx.strategy, chosen_model=result.model.id if result and result.model else None,
                candidates=ctx.candidates, reason=(reason or "")[:300], routing_ms=ctx.routing_ms,
            ))
            for u in ctx.usage:
                session.add(UsageEvent(
                    task_id=ctx.task_id, user_id=ctx.user_id, model_id=u.model_id, provider_id=u.provider_id,
                    role=u.role, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                    cost_usd=round(u.cost_usd, 8), latency_ms=u.latency_ms, ttft_ms=u.ttft_ms,
                    success=u.success, error_kind=u.error_kind,
                ))
                spend_guard.record(u.provider_id, u.cost_usd)
            user = await session.get(User, ctx.user_id)
            balance = user.credits if user else 0
            trial_remaining = user.trial_remaining if user else 0
            await session.commit()
    except Exception:
        log.exception("Could not save results for task %s", ctx.task_id)
        em.emit("error", code="save_failed", retryable=True,
                message="The answer couldn't be saved. Please try again." if has_answer else
                "Something went wrong on our side. Please try again.")
        return

    if not has_answer:
        code, message, retryable = error or ("empty", "No answer was produced. You weren't charged.", True)
        em.emit("error", code=code, message=message, retryable=retryable, upgrade=code == "upgrade_required",
                balance=balance, trial_remaining=trial_remaining if ctx.is_guest else None, stopped=ctx.stopped,
                pick_auto=code in PICK_AUTO_CODES or None)
        return
    em.emit(
        "done",
        message_id=message_id,
        conversation_id=ctx.conversation_id,
        content=result.content if result is not None else "",
        credits_charged=charged,
        balance=balance,
        trial_remaining=trial_remaining if ctx.is_guest else None,
        low_credits=(not ctx.is_guest) and balance <= allowance(ctx.plan) * 0.2,
        duration_ms=duration_ms,
        meta=meta,
    )
