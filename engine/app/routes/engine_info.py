"""Public engine info: connected models, live status, real usage stats, routing preview."""
from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import settings_store
from ..db import get_session
from ..deps import client_ip, optional_user
from ..models import RoutingLog, Task, User, utcnow
from ..plans import GUEST_PLAN
from ..providers.catalog import CLOUD_PROVIDERS
from ..providers.health import health
from ..providers.registry import registry
from ..ratelimit import enforce
from ..engine import router as model_router
from ..engine.classifier import classify
from ..engine.strategies import STRATEGY_LABEL
from .chat import choose_strategy
from .common import tiers_for

router = APIRouter(prefix="/engine", tags=["engine"])


@router.get("/models")
async def models(user: User | None = Depends(optional_user)) -> dict[str, Any]:
    tiers = tiers_for(user) if user else GUEST_PLAN.model_tiers
    out = []
    for model in sorted(registry.available_models(), key=lambda m: (m.provider_id, -m.q("chat"))):
        public = registry.model_public(model)
        public["status"] = health.status(model.provider_id)
        public["locked"] = model.tier not in tiers
        out.append(public)
    return {
        "models": out,
        "providers": sorted({registry.provider_name(m.provider_id) for m in registry.available_models()}),
        "mock_mode": registry.mock_mode,
        "catalog": [{"id": p.id, "name": p.name, "env": p.env_keys[0], "connected": p.id in registry.providers,
                     "website": p.website} for p in CLOUD_PROVIDERS],
    }


@router.get("/status")
async def status() -> dict[str, Any]:
    providers = []
    for pid, spec in sorted(registry.providers.items(), key=lambda kv: kv[1].name):
        snap = health.snapshot(pid)
        providers.append({
            "id": pid,
            "name": spec.name,
            "status": snap["status"],
            "success_rate": snap["success_rate"],
            "latency_ms": snap["latency_ms"],
            "simulated": spec.is_mock,
            "local": spec.is_local,
            "models": sum(1 for m in registry.available_models() if m.provider_id == pid),
        })
    statuses = {p["status"] for p in providers}
    overall = "operational" if statuses <= {"operational"} else ("major_outage" if statuses <= {"down", "disabled"} else "degraded")
    return {"overall": overall if providers else "no_providers", "providers": providers,
            "mock_mode": registry.mock_mode, "checked_at": int(time.time())}


@router.get("/stats")
async def stats(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Real numbers only (shown on the landing page)."""
    since = utcnow() - timedelta(hours=24)
    total = await session.scalar(select(func.count()).select_from(Task).where(Task.status == "done")) or 0
    day = await session.scalar(select(func.count()).select_from(Task).where(Task.status == "done", Task.started_at >= since)) or 0
    avg_routing = await session.scalar(select(func.avg(RoutingLog.routing_ms)).where(RoutingLog.created_at >= since))
    models_ = registry.available_models()
    return {
        "tasks_total": int(total),
        "tasks_24h": int(day),
        "avg_routing_ms": int(avg_routing) if avg_routing else None,
        "models_connected": len(models_),
        "providers_connected": len({m.provider_id for m in models_}),
        "mock_mode": registry.mock_mode,
    }


@router.get("/route-preview")
async def route_preview(request: Request, q: str = Query(min_length=1, max_length=2_000),
                        mode: str = Query(default="auto", max_length=20),
                        user: User | None = Depends(optional_user)) -> dict[str, Any]:
    """Classify + rank without running anything (powers the live router graph)."""
    await enforce(f"preview:{client_ip(request)}", 40, 60)
    started = time.perf_counter()
    classification = classify(q, mode)
    tiers = tiers_for(user) if user else GUEST_PLAN.model_tiers
    try:
        strategy = choose_strategy(classification.intent, mode, False, GUEST_PLAN, True, q, None)
    except Exception:
        strategy = "single"
    task = "image" if classification.intent == "image" else classification.intent
    role = "coder" if strategy == "pipeline" else "main"
    ranked = model_router.rank(task, classification.difficulty, tiers, settings_store.routing_weights(), role=role)
    elapsed = (time.perf_counter() - started) * 1000
    return {
        "classification": classification.public(),
        "strategy": strategy,
        "strategy_label": STRATEGY_LABEL.get(strategy, strategy),
        "candidates": [c.public() | {"reason": c.reason} for c in ranked[:6]],
        "picked": ranked[0].public() | {"reason": ranked[0].reason} if ranked else None,
        "routing_ms": round(elapsed, 2),
        "mock_mode": registry.mock_mode,
    }
