"""Rate limiting: in memory, or shared when several engines run: in Redis (REDIS_URL), else the database if hosted.

The shared kinds count from the first try until the window is over."""
from __future__ import annotations

import hashlib
import logging
import random
import time
from collections import deque

from .config import settings
from .errors import ApiError

log = logging.getLogger("engine.ratelimit")


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._redis = None

    async def init(self) -> None:
        if not settings.redis_url:
            return
        try:
            import redis.asyncio as aioredis  # type: ignore[import-not-found]

            self._redis = aioredis.from_url(settings.redis_url)
            await self._redis.ping()
            log.info("Rate limiter using Redis")
        except Exception as exc:  # pragma: no cover - optional dependency
            log.warning("Redis unavailable (%s); using in-memory rate limits", exc)
            self._redis = None

    async def hit(self, key: str, limit: int, window_s: int) -> tuple[bool, int]:
        """Record one hit. Returns (allowed, retry_after_seconds)."""
        if self._redis is not None:  # pragma: no cover - needs a Redis server
            bucket = f"rl:{key}"
            count = await self._redis.incr(bucket)
            if count == 1:
                await self._redis.expire(bucket, window_s)
            return count <= limit, max(1, int(await self._redis.ttl(bucket)))

        if settings.hosted:
            try:
                return await self._hit_database(key, limit, window_s)
            except Exception as exc:  # noqa: BLE001 - still limited, by this engine alone
                log.warning("Shared rate limits unavailable (%s); counting in memory", type(exc).__name__)

        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - window_s:
            hits.popleft()
        if len(hits) >= limit:
            return False, int(window_s - (now - hits[0])) + 1
        hits.append(now)
        return True, 0

    async def _hit_database(self, key: str, limit: int, window_s: int) -> tuple[bool, int]:
        from sqlalchemy import case, delete
        from sqlalchemy.dialects import postgresql, sqlite

        from .db import IS_SQLITE, SessionLocal
        from .models import RateHit

        now = time.time()
        row = (sqlite if IS_SQLITE else postgresql).insert(RateHit).values(
            key=hashlib.sha256(key.encode()).hexdigest(), count=1, expires_at=now + window_s)
        over = RateHit.expires_at <= now
        counted = row.on_conflict_do_update(index_elements=[RateHit.key], set_={
            "count": case((over, 1), else_=RateHit.count + 1),
            "expires_at": case((over, row.excluded.expires_at), else_=RateHit.expires_at),
        }).returning(RateHit.count, RateHit.expires_at)
        async with SessionLocal() as session:
            count, expires_at = (await session.execute(counted)).one()
            if random.random() < 0.01:
                await session.execute(delete(RateHit).where(RateHit.expires_at < now))
            await session.commit()
        return count <= limit, max(1, int(expires_at - now) + 1)

    def sweep(self) -> None:
        """Drop empty buckets so memory stays bounded."""
        now = time.monotonic()
        for key in [k for k, v in self._hits.items() if not v or v[-1] < now - 86_400]:
            self._hits.pop(key, None)


limiter = RateLimiter()


async def enforce(key: str, limit: int, window_s: int, message: str = "You're going a little fast. Try again in a moment.") -> None:
    allowed, retry_after = await limiter.hit(key, limit, window_s)
    if not allowed:
        raise ApiError(429, "rate_limited", message, {"retry_after": retry_after})
