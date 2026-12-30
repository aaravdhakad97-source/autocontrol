"""Small key/value store for runtime settings the admin can edit (routing weights,
kill switches, simulator controls). Cached in memory, persisted in app_settings."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from .db import SessionLocal
from .models import AppSetting, utcnow

DEFAULT_WEIGHTS: dict[str, float] = {"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15}

_cache: dict[str, Any] = {}


async def load_all() -> None:
    async with SessionLocal() as session:
        rows = (await session.execute(select(AppSetting))).scalars().all()
        _cache.clear()
        for row in rows:
            _cache[row.key] = row.value


def get(key: str, default: Any = None) -> Any:
    return _cache.get(key, default)


async def set_value(key: str, value: Any) -> None:
    async with SessionLocal() as session:
        row = await session.get(AppSetting, key)
        if row is None:
            session.add(AppSetting(key=key, value=value))
        else:
            row.value = value
            row.updated_at = utcnow()
        await session.commit()
    _cache[key] = value


def routing_weights() -> dict[str, float]:
    stored = get("routing_weights") or {}
    weights = {k: float(stored.get(k, v)) for k, v in DEFAULT_WEIGHTS.items()}
    total = sum(weights.values()) or 1.0
    return {k: round(v / total, 4) for k, v in weights.items()}
