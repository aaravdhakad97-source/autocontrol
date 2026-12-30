"""Key pools: several keys per provider, rotated round-robin, with per-key cooldowns.

* 429            -> key cools down (Retry-After, else exponential up to 10 min)
* 402            -> key marked 'quota' for an hour, then re-probed
* 401 / 403      -> key marked 'invalid' until the health loop proves it works again

Hosts with both free and paid models (OpenRouter's ':free' models): running out of credit
only blocks the key's paid models, and a free model's rate limit only blocks its free models.
The other kind keeps working with the same key.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .base import ProviderError


DAILY_S = 900.0  # a wait longer than this is a used-up allowance, worth remembering across a restart


@dataclass
class KeyState:
    id: str
    provider_id: str
    secret: str
    label: str = ""
    source: str = "env"  # env | db
    status: str = "active"  # active | cooling | quota | invalid
    cooldown_until: float = 0.0
    failures: int = 0
    last_used: float = 0.0
    last_error: str = ""
    # A block on only the paid or only the free models of this key: scope -> monotonic time it ends.
    blocked_until: dict[str, float] = field(default_factory=dict)

    def usable(self, now: float | None = None, *, free: bool = False) -> bool:
        now = time.monotonic() if now is None else now
        if now < self.blocked_until.get("free" if free else "paid", 0.0):
            return False
        if self.status == "active":
            return True
        if self.status in ("cooling", "quota"):
            return now >= self.cooldown_until
        return False

    def blocked(self, scope: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return now < self.blocked_until.get(scope, 0.0)

    def public(self) -> dict:
        from ..security import mask_key

        now = time.monotonic()
        return {
            "id": self.id,
            "label": self.label,
            "source": self.source,
            "masked": mask_key(self.secret),
            "status": self.status,
            "cooldown_s": max(0, int(self.cooldown_until - now)),
            "failures": self.failures,
            "last_error": self.last_error,
            "blocked": {scope: int(until - now) for scope, until in self.blocked_until.items() if until > now},
        }


class KeyPool:
    def __init__(self) -> None:
        self._keys: dict[str, list[KeyState]] = {}

    def set_keys(self, provider_id: str, entries: list[tuple[str, str, str, str]]) -> None:
        """entries: (key_id, label, secret, source). Keeps the state of keys that stay."""
        previous = {k.id: k for k in self._keys.get(provider_id, [])}
        fresh: list[KeyState] = []
        for key_id, label, secret, source in entries:
            state = previous.get(key_id) or KeyState(id=key_id, provider_id=provider_id, secret=secret)
            state.secret, state.label, state.source = secret, label, source
            fresh.append(state)
        self._keys[provider_id] = fresh

    def drop(self, provider_id: str) -> None:
        self._keys.pop(provider_id, None)

    def keys(self, provider_id: str) -> list[KeyState]:
        return list(self._keys.get(provider_id, []))

    def has_usable(self, provider_id: str, *, free: bool = False) -> bool:
        now = time.monotonic()
        return any(k.usable(now, free=free) for k in self._keys.get(provider_id, []))

    def count_usable(self, provider_id: str, exclude: set[str] | None = None, *, free: bool = False) -> int:
        now = time.monotonic()
        return sum(1 for k in self._keys.get(provider_id, []) if k.usable(now, free=free) and k.id not in (exclude or set()))

    def wait_left(self, provider_id: str, *, free: bool = False) -> float:
        """Seconds until this provider has a usable key again (0: now; infinite: out of credit or rejected)."""
        now = time.monotonic()
        waits = []
        for k in self._keys.get(provider_id, []):
            if k.status in ("invalid", "quota") and not k.usable(now, free=free):
                continue
            waits.append(max(0.0, k.blocked_until.get("free" if free else "paid", 0.0) - now,
                             k.cooldown_until - now if k.status == "cooling" else 0.0))
        return min(waits, default=float("inf"))

    def acquire(self, provider_id: str, exclude: set[str] | None = None, *, free: bool = False) -> KeyState | None:
        """Least-recently-used usable key (spreads load evenly across the pool). `free`: the key is for a
        model that costs nothing, which still works on a key that's out of credit."""
        now = time.monotonic()
        usable = [k for k in self._keys.get(provider_id, []) if k.usable(now, free=free) and k.id not in (exclude or set())]
        if not usable:
            return None
        key = min(usable, key=lambda k: k.last_used)
        key.last_used = now
        return key

    def report_success(self, key: KeyState, *, free: bool = False) -> None:
        key.status = "active"
        key.failures = 0
        key.cooldown_until = 0.0
        key.blocked_until.pop("free" if free else "paid", None)

    def report_failure(self, key: KeyState, error: ProviderError, *, scope: str | None = None) -> str | None:
        """Update key state. Returns a status change worth alerting on, if any.

        `scope` ("paid" or "free"): the problem only concerns that kind of model on this key, so only
        that kind is blocked and the key stays in use for the other."""
        now = time.monotonic()
        key.failures += 1
        key.last_error = error.message[:160]
        if error.kind == "rate_limit":
            wait = error.retry_after if error.retry_after else min(600.0, 15.0 * 2 ** min(key.failures - 1, 5))
            if scope is not None:
                key.blocked_until[scope] = now + wait
                return "quota" if wait > DAILY_S else None
            key.status, key.cooldown_until = "cooling", now + wait
            return "quota" if wait > DAILY_S else None
        if error.kind == "payment":
            if scope is not None:
                key.blocked_until[scope] = now + 3600
                return "quota"
            key.status, key.cooldown_until = "quota", now + 3600
            return "quota"
        if error.kind in ("auth", "forbidden"):
            key.status = "invalid"
            return "invalid"
        return None

    def restore(self, key: KeyState) -> None:
        key.status, key.cooldown_until, key.failures = "active", 0.0, 0
        key.blocked_until.clear()
