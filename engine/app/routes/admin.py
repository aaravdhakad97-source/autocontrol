"""Admin dashboard API (admins only).

Provider health board, kill switches, add/rotate/remove keys (encrypted at rest, only
ever returned masked), custom OpenAI-compatible providers, model enable/disable, routing
weights, users and credits, abuse flags, routing log, error log with replay, usage charts,
simulator controls.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import credits, numbers, settings_store
from ..config import settings
from ..db import get_session
from ..deps import require_admin
from ..errors import ApiError
from ..models import HealthEvent, Message, ProviderKey, RoutingLog, Task, UsageEvent, User, utcnow
from ..plans import PLANS, USD_PER_CREDIT
from ..providers import custom, profiles
from ..providers.base import ProviderError
from ..providers.catalog import CLOUD_BY_ID, CLOUD_PROVIDERS
from ..providers.health import health
from ..providers.openai_compat import OpenAICompatAdapter
from ..providers.registry import registry
from ..security import encrypt_secret
from ..engine import pipeline, router as model_router
from ..engine.classifier import classify
from ..engine.line import line
from .billing import stripe_test
from .common import tiers_for

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/whoami")
async def whoami() -> dict[str, Any]:
    """200 for admins, 401/403 for everyone else (the router's guard). The web app asks this on the
    server before it renders /admin, so non-admins get a plain 404 and never load the dashboard."""
    return {"admin": True}


class KillIn(BaseModel):
    killed: bool


class KeyIn(BaseModel):
    key: str = Field(min_length=8, max_length=500)
    label: str = Field(default="", max_length=80)


class CustomProviderIn(BaseModel):
    name: str = Field(max_length=80)
    base_url: str = Field(max_length=300)
    key: str = Field(default="", max_length=500)
    models: list[str] = Field(default_factory=list, max_length=60)  # for servers without a /models list


class ToggleModelIn(BaseModel):
    model_id: str = Field(max_length=200)
    enabled: bool


class WeightsIn(BaseModel):
    quality: float = Field(ge=0, le=1)
    reliability: float = Field(ge=0, le=1)
    speed: float = Field(ge=0, le=1)
    cost: float = Field(ge=0, le=1)


class CreditsIn(BaseModel):
    amount: int = Field(ge=-1_000_000, le=1_000_000)
    note: str = Field(default="", max_length=200)


class PlanIn(BaseModel):
    plan_id: str = Field(max_length=32)


class FlagIn(BaseModel):
    flag: str | None = Field(default=None, max_length=120)


class SimulatorIn(BaseModel):
    provider_id: str = Field(max_length=64)
    outage: bool | None = None
    failure_rate: float | None = Field(default=None, ge=0, le=1)
    reject_key: bool | None = None  # failover drill: answer like a revoked API key (401)


def _iso(value: Any) -> str | None:
    return value.isoformat() + "Z" if value else None


# ------------------------------------------------------------------- overview
@router.get("/overview")
async def overview(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    now = utcnow()
    day = now - timedelta(hours=24)
    count = func.count()
    users_total = await session.scalar(select(count).select_from(User).where(User.is_guest.is_(False))) or 0
    guests_total = await session.scalar(select(count).select_from(User).where(User.is_guest.is_(True))) or 0
    signups = await session.scalar(select(count).select_from(User).where(User.is_guest.is_(False), User.created_at >= day)) or 0
    row = (await session.execute(
        select(count, func.sum(case((Task.status == "done", 1), else_=0)), func.sum(case((Task.status == "failed", 1), else_=0)),
               func.sum(Task.credits_charged)).where(Task.started_at >= day)
    )).one()
    tasks, done, failed, credits_charged = int(row[0] or 0), int(row[1] or 0), int(row[2] or 0), int(row[3] or 0)
    spend = float(await session.scalar(select(func.sum(UsageEvent.cost_usd)).where(UsageEvent.created_at >= day)) or 0.0)
    attempts = (await session.execute(
        select(count, func.sum(case((UsageEvent.success.is_(True), 1), else_=0))).where(UsageEvent.created_at >= day)
    )).one()

    since = now - timedelta(days=14)
    task_days = (await session.execute(
        select(func.date(Task.started_at), count, func.sum(Task.credits_charged)).where(Task.started_at >= since)
        .group_by(func.date(Task.started_at))
    )).all()
    cost_days = dict((await session.execute(
        select(func.date(UsageEvent.created_at), func.sum(UsageEvent.cost_usd)).where(UsageEvent.created_at >= since)
        .group_by(func.date(UsageEvent.created_at))
    )).all())
    days = []
    for offset in range(13, -1, -1):
        date_key = (now - timedelta(days=offset)).date().isoformat()
        match = next((t for t in task_days if str(t[0]) == date_key), None)
        days.append({"date": date_key, "tasks": int(match[1]) if match else 0, "credits": int(match[2] or 0) if match else 0,
                     "cost_usd": round(float(cost_days.get(date_key) or 0.0), 4)})
    return {
        "users_total": int(users_total),
        "guests_total": int(guests_total),
        "signups_24h": int(signups),
        "tasks_24h": tasks,
        "tasks_done_24h": done,
        "tasks_failed_24h": failed,
        "success_rate_24h": round(done / tasks, 4) if tasks else None,
        "model_calls_24h": int(attempts[0] or 0),
        "model_success_24h": round(int(attempts[1] or 0) / int(attempts[0]), 4) if attempts[0] else None,
        "spend_usd_24h": round(spend, 4),
        "credits_charged_24h": credits_charged,
        "credit_value_usd_24h": round(credits_charged * USD_PER_CREDIT, 2),
        "running_tasks": line.working,
        "waiting_tasks": len(line.waiting),
        "places": line.places,
        "providers_connected": len(registry.providers),
        "models_available": len(registry.available_models()),
        "mock_mode": registry.mock_mode,
        "daily": days,
    }


@router.get("/business")
async def business(days: int = Query(default=30, ge=7, le=365), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return {**await numbers.business(session, days), "stripe_test": stripe_test(), "stripe_enabled": settings.stripe_enabled}


# ------------------------------------------------------------------ providers
@router.get("/providers")
async def providers() -> dict[str, Any]:
    connected = [registry.provider_view(pid) for pid in sorted(registry.providers, key=lambda p: registry.providers[p].name)]
    catalog = [{"id": p.id, "name": p.name, "env": list(p.env_keys), "website": p.website, "aggregator": p.aggregator,
                "connected": p.id in registry.providers} for p in CLOUD_PROVIDERS]
    return {"providers": connected, "catalog": catalog, "mock_mode": registry.mock_mode,
            "weights": settings_store.routing_weights()}


def _require_provider(provider_id: str) -> None:
    if provider_id not in registry.providers and provider_id not in CLOUD_BY_ID and provider_id not in registry.custom:
        raise ApiError(404, "not_found", "Unknown provider.")


@router.post("/custom-providers")
async def add_custom_provider(body: CustomProviderIn, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Connect any OpenAI-compatible server. It's tested before anything is saved, so a typo in the
    address or a wrong key leaves nothing behind."""
    secret = body.key.strip()
    try:
        name = custom.clean_name(body.name)
        base_url, local = await custom.check_base_url(body.base_url)
        models = custom.clean_models(body.models)
    except custom.CustomProviderError as exc:
        raise ApiError(400, "invalid", str(exc)) from None
    if secret and len(secret) < 8:
        raise ApiError(400, "invalid", "That API key looks too short.")
    records = custom.records()
    if len(records) >= custom.MAX_PROVIDERS:
        raise ApiError(400, "too_many", f"You can add up to {custom.MAX_PROVIDERS} custom providers.")
    if any(r["base_url"] == base_url for r in records):
        raise ApiError(409, "exists", "That server is already connected.")
    if name.lower() in {str(r.get("name", "")).lower() for r in records} | {p.name.lower() for p in CLOUD_PROVIDERS}:
        raise ApiError(409, "exists", "That name is already used. Pick another one.")

    record = {"id": custom.new_id(name, {r["id"] for r in records}), "name": name, "base_url": base_url,
              "local": local, "models": models, "created_at": int(time.time())}
    probe = OpenAICompatAdapter(custom.build_spec(record), registry.http)
    listed: list[dict[str, Any]] = []
    try:
        listed = await asyncio.wait_for(probe.list_models(secret or None), timeout=20)
    except ProviderError as exc:
        if not (exc.kind == "not_found" and models):  # no /models route is fine when the names were typed
            raise ApiError(400, "check_failed", f"{custom.explain(exc, local)} Nothing was saved.") from None
    except asyncio.TimeoutError:
        raise ApiError(400, "check_failed", "The server didn't answer within 20 seconds. Nothing was saved.") from None
    if not models and not any(profiles.for_server(str(item.get("id")), item, local) for item in listed):
        raise ApiError(400, "no_models", "The server answered, but it lists no chat models. "
                                         "Type the model names to use. Nothing was saved.")

    await settings_store.set_value(custom.STORE_KEY, [*records, record])
    if secret:
        session.add(ProviderKey(provider_id=record["id"], label="dashboard", key_encrypted=encrypt_secret(secret),
                                last4=secret[-4:], status="active"))
        await session.commit()
    registry.load_custom()
    await registry.rebuild()
    if listed:
        await registry.apply_listing(record["id"], listed)
    return {"provider": registry.provider_view(record["id"])}


@router.delete("/custom-providers/{provider_id}")
async def remove_custom_provider(provider_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    records = custom.records()
    if not any(r["id"] == provider_id for r in records):
        raise ApiError(404, "not_found", "Custom provider not found.")
    await settings_store.set_value(custom.STORE_KEY, [r for r in records if r["id"] != provider_id])
    await session.execute(delete(ProviderKey).where(ProviderKey.provider_id == provider_id))
    await session.commit()
    if provider_id in health.killed:
        health.killed.discard(provider_id)
        await settings_store.set_value("killed_providers", sorted(health.killed))
    registry.load_custom()  # forgets its keys, models and stats
    await registry.rebuild()
    return {"ok": True}


@router.post("/providers/{provider_id}/kill")
async def kill_switch(provider_id: str, body: KillIn) -> dict[str, Any]:
    _require_provider(provider_id)
    if body.killed:
        health.killed.add(provider_id)
    else:
        health.killed.discard(provider_id)
    await settings_store.set_value("killed_providers", sorted(health.killed))
    return {"killed": provider_id in health.killed}


@router.post("/providers/{provider_id}/keys")
async def add_key(provider_id: str, body: KeyIn, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if provider_id not in CLOUD_BY_ID and provider_id not in registry.custom:
        raise ApiError(404, "not_found", "Keys can only be added for cloud and custom providers.")
    secret = body.key.strip()
    row = ProviderKey(provider_id=provider_id, label=body.label.strip() or "dashboard", key_encrypted=encrypt_secret(secret),
                      last4=secret[-4:], status="active")
    session.add(row)
    await session.commit()
    await registry.rebuild()
    adapter = registry.adapters.get(provider_id)
    ok, message = False, "provider not loaded"
    if adapter is not None:
        try:
            ok, message = await asyncio.wait_for(adapter.health_check(secret), timeout=15)
        except Exception as exc:  # report, never leak the key
            ok, message = False, type(exc).__name__
    if ok:
        registry.spawn_discovery([provider_id])
    return {"provider": registry.provider_view(provider_id) if provider_id in registry.providers else None,
            "check": {"ok": ok, "message": message if ok else f"Saved, but the provider didn't accept it ({message})."}}


@router.delete("/keys/{key_id}")
async def delete_key(key_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    if key_id.startswith("env-"):
        raise ApiError(400, "env_key", "This key comes from .env. Remove it there; the engine reloads automatically.")
    row = await session.get(ProviderKey, key_id)
    if row is None:
        raise ApiError(404, "not_found", "Key not found.")
    await session.delete(row)
    await session.commit()
    await registry.rebuild()
    return {"ok": True}


@router.post("/providers/{provider_id}/check")
async def check_provider(provider_id: str) -> dict[str, Any]:
    if provider_id not in registry.providers:
        raise ApiError(404, "not_found", "Provider not connected.")
    spec = registry.providers[provider_id]
    adapter = registry.adapters[provider_id]
    key = registry.keys.acquire(provider_id) if spec.requires_key else None
    if spec.requires_key and key is None:
        return {"ok": False, "message": "No usable key (all cooling down or invalid)."}
    try:
        ok, message = await asyncio.wait_for(adapter.health_check(key.secret if key else None), timeout=15)
    except Exception as exc:
        ok, message = False, type(exc).__name__
    change = health.record_check(provider_id, ok, message)
    if change:
        await registry.record_event(provider_id, change, message)
    return {"ok": ok, "message": message, "provider": registry.provider_view(provider_id)}


@router.post("/providers/{provider_id}/discover")
async def discover(provider_id: str) -> dict[str, Any]:
    if provider_id not in registry.providers:
        raise ApiError(404, "not_found", "Provider not connected.")
    await registry.discover(provider_id)
    return {"discovery": registry.discovery_info.get(provider_id), "provider": registry.provider_view(provider_id)}


@router.post("/simulator")
async def simulator(body: SimulatorIn) -> dict[str, Any]:
    spec = registry.providers.get(body.provider_id)
    if spec is None or not spec.is_mock:
        raise ApiError(404, "not_found", "Simulator not running.")
    runtime = registry.mock_runtime
    if body.outage is not None:
        runtime.outage[body.provider_id] = body.outage
    if body.failure_rate is not None:
        runtime.failure_rate[body.provider_id] = body.failure_rate
    if body.reject_key is not None:
        runtime.rejected_key[body.provider_id] = body.reject_key
    await settings_store.set_value("simulator", {"outage": runtime.outage, "failure_rate": runtime.failure_rate,
                                                 "rejected_key": runtime.rejected_key})
    return {"provider": registry.provider_view(body.provider_id)}


# --------------------------------------------------------------------- models
@router.get("/models")
async def models(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    week = utcnow() - timedelta(days=7)
    rows = (await session.execute(
        select(UsageEvent.model_id, func.count(), func.sum(case((UsageEvent.success.is_(True), 1), else_=0)),
               func.avg(UsageEvent.latency_ms), func.avg(UsageEvent.ttft_ms), func.sum(UsageEvent.cost_usd),
               func.sum(UsageEvent.output_tokens))
        .where(UsageEvent.created_at >= week).group_by(UsageEvent.model_id)
    )).all()
    usage = {r[0]: {"calls": int(r[1]), "success_rate": round(int(r[2] or 0) / int(r[1]), 4) if r[1] else None,
                    "avg_latency_ms": int(r[3]) if r[3] else None, "avg_ttft_ms": int(r[4]) if r[4] else None,
                    "cost_usd": round(float(r[5] or 0), 4), "output_tokens": int(r[6] or 0)} for r in rows}
    out = []
    for model in sorted(registry.models.values(), key=lambda m: (m.provider_id, m.display_name)):
        stats = health.model_stats(model.id)
        out.append({
            **registry.model_public(model),
            "enabled": model.id not in registry.disabled_models,
            "unavailable": model.id in registry.unavailable,
            "retired": model.id in registry.retired_ids(),  # answered "not found"; switching it on retries it
            # headline score for the table (chat, or the model's own specialty for image/audio
            # models) plus the full per-task profile the router actually uses
            "quality": round(model.quality.get("chat", max(model.quality.values(), default=0.0)), 3),
            "best_task": max(model.quality, key=model.quality.__getitem__) if model.quality else None,
            "quality_by_task": model.quality,
            "speed_tps": round(health.tps(model), 1),
            "ttft_ms": int(health.ttft(model)),
            "live_success": round(stats.success, 3),
            "usage_7d": usage.get(model.id),
        })
    return {"models": out}


@router.post("/models/toggle")
async def toggle_model(body: ToggleModelIn) -> dict[str, Any]:
    if body.model_id not in registry.models:
        raise ApiError(404, "not_found", "Unknown model.")
    if body.enabled:
        registry.disabled_models.discard(body.model_id)
        await registry.unretire(body.model_id)
    else:
        registry.disabled_models.add(body.model_id)
    await settings_store.set_value("disabled_models", sorted(registry.disabled_models))
    return {"model_id": body.model_id, "enabled": body.enabled}


@router.get("/weights")
async def get_weights() -> dict[str, Any]:
    return {"weights": settings_store.routing_weights(), "defaults": settings_store.DEFAULT_WEIGHTS}


@router.put("/weights")
async def put_weights(body: WeightsIn) -> dict[str, Any]:
    values = body.model_dump()
    if sum(values.values()) <= 0:
        raise ApiError(400, "invalid_weights", "At least one weight must be above zero.")
    await settings_store.set_value("routing_weights", values)
    return {"weights": settings_store.routing_weights()}


# ---------------------------------------------------------------------- users
@router.get("/users")
async def users(q: str | None = Query(default=None, max_length=200), guests: bool = False, limit: int = Query(default=100, le=500),
                session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    query = select(User)
    if not guests:
        query = query.where(User.is_guest.is_(False))
    if q:
        query = query.where(User.email.ilike(f"%{q.strip()}%"))
    rows = (await session.execute(query.order_by(User.created_at.desc()).limit(limit))).scalars().all()
    ids = [u.id for u in rows]
    counts = dict((await session.execute(
        select(Task.user_id, func.count()).where(Task.user_id.in_(ids)).group_by(Task.user_id)
    )).all()) if ids else {}
    return {"users": [{
        "id": u.id, "email": u.email, "name": u.name, "plan_id": u.plan_id, "credits": u.credits, "is_admin": u.is_admin,
        "is_guest": u.is_guest, "abuse_flag": u.abuse_flag, "streak_days": u.streak_days, "tasks": int(counts.get(u.id, 0)),
        "signup_ip": u.signup_ip, "created_at": _iso(u.created_at),
    } for u in rows]}


async def _user(session: AsyncSession, user_id: str) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise ApiError(404, "not_found", "User not found.")
    return user


@router.post("/users/{user_id}/credits")
async def adjust_credits(user_id: str, body: CreditsIn, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    user = await _user(session, user_id)
    if body.amount == 0:
        raise ApiError(400, "invalid_amount", "Amount can't be zero.")
    key = f"admin:{uuid.uuid4().hex}"
    try:
        if body.amount > 0:
            await credits.grant(session, user.id, body.amount, "admin_grant", idem_key=key, note=body.note or "Admin grant")
        else:
            await credits.debit(session, user.id, -body.amount, "admin_debit", idem_key=key, note=body.note or "Admin debit")
    except credits.InsufficientCredits:
        await session.rollback()
        raise ApiError(400, "insufficient_credits", "The user doesn't have that many credits.") from None
    await session.commit()
    return {"credits": await credits.balance_of(session, user.id)}


@router.post("/users/{user_id}/plan")
async def set_plan(user_id: str, body: PlanIn, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    user = await _user(session, user_id)
    if body.plan_id not in PLANS:
        raise ApiError(400, "invalid_plan", "Unknown plan.")
    user.plan_id = body.plan_id
    await session.commit()
    return {"plan_id": user.plan_id}


@router.post("/users/{user_id}/flag")
async def flag_user(user_id: str, body: FlagIn, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    user = await _user(session, user_id)
    user.abuse_flag = (body.flag or "").strip() or None
    await session.commit()
    return {"abuse_flag": user.abuse_flag}


# ------------------------------------------------------------- routing & errors
@router.get("/routing")
async def routing_log(limit: int = Query(default=80, le=500), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.execute(select(RoutingLog).order_by(RoutingLog.created_at.desc()).limit(limit))).scalars().all()
    return {"entries": [{
        "id": r.id, "task_id": r.task_id, "intent": r.intent, "difficulty": r.difficulty, "confidence": r.confidence,
        "method": r.method, "strategy": r.strategy, "chosen_model": r.chosen_model, "reason": r.reason,
        "routing_ms": r.routing_ms, "candidates": r.candidates, "created_at": _iso(r.created_at),
    } for r in rows]}


@router.get("/errors")
async def errors(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    failed_calls = (await session.execute(
        select(UsageEvent).where(UsageEvent.success.is_(False)).order_by(UsageEvent.created_at.desc()).limit(100)
    )).scalars().all()
    events = (await session.execute(select(HealthEvent).order_by(HealthEvent.created_at.desc()).limit(100))).scalars().all()
    failed_tasks = (await session.execute(
        select(Task).where(Task.status == "failed").order_by(Task.started_at.desc()).limit(50)
    )).scalars().all()
    return {
        "failed_calls": [{"model_id": e.model_id, "provider_id": e.provider_id, "role": e.role, "error_kind": e.error_kind,
                          "latency_ms": e.latency_ms, "task_id": e.task_id, "created_at": _iso(e.created_at)} for e in failed_calls],
        "health_events": [{"provider_id": e.provider_id, "kind": e.kind, "message": e.message,
                           "created_at": _iso(e.created_at)} for e in events],
        "failed_tasks": [{"id": t.id, "intent": t.intent, "difficulty": t.difficulty, "strategy": t.strategy,
                          "error": t.error, "started_at": _iso(t.started_at)} for t in failed_tasks],
    }


@router.post("/replay/{task_id}")
async def replay(task_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Re-run classification + routing for a past task (nothing is executed or charged)."""
    task = await session.get(Task, task_id)
    if task is None:
        raise ApiError(404, "not_found", "Task not found.")
    original = await session.scalar(select(RoutingLog).where(RoutingLog.task_id == task_id).limit(1))
    message = await session.scalar(
        select(Message).where(Message.conversation_id == task.conversation_id, Message.role == "user",
                              Message.created_at <= task.started_at).order_by(Message.created_at.desc()).limit(1)
    )
    if message is None:
        raise ApiError(404, "not_found", "The original message is gone (deleted conversation).")
    owner = await session.get(User, task.user_id)
    meta = message.meta or {}
    classification = classify(message.content, meta.get("mode", "auto"), meta.get("attachments") or [])
    tiers = tiers_for(owner) if owner else frozenset({"free"})
    task_kind = "image" if classification.intent == "image" else classification.intent
    ranked = model_router.rank(task_kind, classification.difficulty, tiers, settings_store.routing_weights(),
                               role="coder" if task.strategy == "pipeline" else "main")
    return {
        "task": {"id": task.id, "status": task.status, "strategy": task.strategy, "error": task.error,
                 "credits_charged": task.credits_charged, "cost_usd": task.cost_usd, "started_at": _iso(task.started_at)},
        "prompt": message.content[:2_000],
        "original": {"intent": original.intent, "difficulty": original.difficulty, "chosen_model": original.chosen_model,
                     "candidates": original.candidates, "reason": original.reason} if original else None,
        "now": {"classification": classification.public(),
                "candidates": [c.public() | {"reason": c.reason} for c in ranked[:6]]},
    }
