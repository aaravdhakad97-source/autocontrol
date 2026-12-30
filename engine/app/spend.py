"""Engine-wide spend cap on real provider cost.

This is the second line of defence. The first is the hard monthly cap you set on each AI
provider's own billing page. When today's or this month's spend reaches SPEND_CAP_DAILY_USD /
SPEND_CAP_MONTHLY_USD, the router only uses models that cost nothing to run (local Ollama
models, simulators) until the period ends. Admins get an alert at 80 % and at 100 %.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from datetime import time as dtime
from typing import Any

from sqlalchemy import func, select

from .config import settings
from .providers.base import ModelSpec

log = logging.getLogger("engine.spend")

REFRESH_S = 30


def _free_providers() -> set[str]:
    """Providers whose usage costs no money (simulators and local Ollama)."""
    from .providers.catalog import MOCK_PROVIDERS

    return {p.id for p in MOCK_PROVIDERS} | {"ollama"}


def costs_nothing(model: ModelSpec) -> bool:
    if model.is_local or model.is_mock:
        return True
    return model.price_in <= 0 and model.price_out <= 0 and model.image_price <= 0


class SpendGuard:
    def __init__(self) -> None:
        self.day_usd = 0.0
        self.month_usd = 0.0
        self._checked = 0.0
        self._lock = asyncio.Lock()
        self._alerted: set[str] = set()

    @staticmethod
    def _caps() -> tuple[float, float]:
        return max(0.0, settings.spend_cap_daily_usd), max(0.0, settings.spend_cap_monthly_usd)

    @property
    def blocked(self) -> bool:
        day_cap, month_cap = self._caps()
        return (day_cap > 0 and self.day_usd >= day_cap) or (month_cap > 0 and self.month_usd >= month_cap)

    def allows(self, model: ModelSpec) -> bool:
        return not self.blocked or costs_nothing(model)

    def record(self, provider_id: str, cost_usd: float) -> None:
        """Count new spend right away (the next refresh replaces it with the stored total)."""
        if cost_usd > 0 and provider_id not in _free_providers():
            self.day_usd += cost_usd
            self.month_usd += cost_usd

    async def refresh(self, force: bool = False) -> None:
        if not force and time.monotonic() - self._checked < REFRESH_S:
            return
        async with self._lock:
            if not force and time.monotonic() - self._checked < REFRESH_S:
                return
            from .db import SessionLocal
            from .models import UsageEvent

            day_start = datetime.combine(datetime.now(timezone.utc).date(), dtime.min)
            month_start = day_start.replace(day=1)
            paid = UsageEvent.provider_id.not_in(_free_providers())
            async with SessionLocal() as session:
                day = await session.scalar(select(func.coalesce(func.sum(UsageEvent.cost_usd), 0.0))
                                           .where(UsageEvent.created_at >= day_start, paid))
                month = await session.scalar(select(func.coalesce(func.sum(UsageEvent.cost_usd), 0.0))
                                             .where(UsageEvent.created_at >= month_start, paid))
            self.day_usd, self.month_usd = float(day or 0.0), float(month or 0.0)
            self._checked = time.monotonic()
        await self._maybe_alert()

    async def _maybe_alert(self) -> None:
        from . import alerts
        from .providers.registry import registry

        today = datetime.now(timezone.utc).date()
        for period, spent, cap, key in (
            ("today", self.day_usd, self._caps()[0], today.isoformat()),
            ("this month", self.month_usd, self._caps()[1], today.strftime("%Y-%m")),
        ):
            if cap <= 0:
                continue
            for level in (100, 80):
                tag = f"{period}:{key}:{level}"
                if spent >= cap * level / 100 and tag not in self._alerted:
                    self._alerted.add(tag)
                    what = ("Paid models are paused until the period ends; only free local models answer."
                            if level == 100 else "Raise the cap in .env if this is expected.")
                    await alerts.send_alert(
                        f"Spend {level}% of the {period} cap",
                        f"Provider cost {period}: ${spent:.2f} of ${cap:.2f}. {what}",
                        http=registry.http,
                    )
                    break

    def status(self) -> dict[str, Any]:
        day_cap, month_cap = self._caps()
        return {
            "day_usd": round(self.day_usd, 4), "month_usd": round(self.month_usd, 4),
            "day_cap_usd": day_cap, "month_cap_usd": month_cap, "blocked": self.blocked,
        }


guard = SpendGuard()
