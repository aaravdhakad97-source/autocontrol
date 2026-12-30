"""Circuit breakers and live performance stats per provider and per model.

Passive tracking: every real request updates success rate (EWMA), latency and
throughput. Active tracking: the health loop pings providers every
HEALTH_INTERVAL_SECONDS, probes open circuits after their cooldown and restores
them automatically when they answer again.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .base import MODEL_PAUSE_S, ModelSpec, ProviderError

FAILURES_TO_OPEN = 3
BASE_COOLDOWN_S = 30.0
MAX_COOLDOWN_S = 300.0
STALL_DEMOTION_S = 600.0  # a model that sent nothing at all ranks low this long (or until it answers)
SILENT_S = 12.0  # a model that lost a race after this long without a word is treated like a stalled one
REMEMBER_S = 3 * 86_400.0  # what was measured about a model is kept this long across restarts
MAX_BUSY_S = 600.0  # a busy model is asked again after this long at the latest
_ALPHA = 0.15  # EWMA smoothing


@dataclass
class Stats:
    success: float = 0.97  # prior: assume healthy until proven otherwise
    latency_ms: float | None = None
    ttft_ms: float | None = None  # first word of the answer
    first_ms: float | None = None  # first sign of life: a thought or a word
    tps: float | None = None
    requests: int = 0
    failures: int = 0
    stalled_until: float = 0.0
    restored_at: float = 0.0  # when these numbers were measured, if they come from before a restart
    paused_until: float = 0.0  # this model alone is skipped until then (its free limit, or its host is busy)
    limit_hits: int = 0  # how often in a row its free limit was used up
    busy_hits: int = 0  # how often in a row it was too busy

    def ok(self, latency_ms: float, ttft_ms: float | None, tps: float | None, first_ms: float | None = None) -> None:
        self.requests += 1
        if first_ms is not None:
            self.first_ms = first_ms if self.first_ms is None else self.first_ms * (1 - _ALPHA) + first_ms * _ALPHA
        self.stalled_until = self.paused_until = 0.0
        self.limit_hits = self.busy_hits = 0
        self.success = self.success * (1 - _ALPHA) + _ALPHA
        self.latency_ms = latency_ms if self.latency_ms is None else self.latency_ms * (1 - _ALPHA) + latency_ms * _ALPHA
        if ttft_ms is not None:
            self.ttft_ms = ttft_ms if self.ttft_ms is None else self.ttft_ms * (1 - _ALPHA) + ttft_ms * _ALPHA
        if tps:
            self.tps = tps if self.tps is None else self.tps * (1 - _ALPHA) + tps * _ALPHA

    def fail(self) -> None:
        self.requests += 1
        self.failures += 1
        self.success = self.success * (1 - _ALPHA)


@dataclass
class Breaker:
    state: str = "closed"  # closed | open | half_open
    consecutive_failures: int = 0
    open_until: float = 0.0
    trips: int = 0
    last_error: str = ""
    last_error_at: float = 0.0
    last_ok_at: float = 0.0
    last_check_ok: bool | None = None
    stats: Stats = field(default_factory=Stats)


class HealthMonitor:
    def __init__(self) -> None:
        self.providers: dict[str, Breaker] = {}
        self.models: dict[str, Stats] = {}
        self.killed: set[str] = set()

    # -- state -------------------------------------------------------------
    def breaker(self, provider_id: str) -> Breaker:
        return self.providers.setdefault(provider_id, Breaker())

    def model_stats(self, model_id: str) -> Stats:
        return self.models.setdefault(model_id, Stats())

    def provider_allowed(self, provider_id: str) -> bool:
        if provider_id in self.killed:
            return False
        b = self.breaker(provider_id)
        if b.state == "open":
            if time.monotonic() >= b.open_until:
                b.state = "half_open"  # let one request probe the provider
                return True
            return False
        return True

    # -- router view (HealthView protocol) ------------------------------------
    def allow(self, model: ModelSpec) -> bool:
        if self.model_stats(model.id).paused_until > time.monotonic():
            return False
        return self.provider_allowed(model.provider_id)

    def wait_left(self, model: ModelSpec) -> float:
        """Seconds until this model may be asked again (0: now)."""
        if model.provider_id in self.killed:
            return float("inf")
        b, now = self.breaker(model.provider_id), time.monotonic()
        return max(0.0, self.model_stats(model.id).paused_until - now, b.open_until - now if b.state == "open" else 0.0)

    def reliability(self, model: ModelSpec) -> float:
        b = self.breaker(model.provider_id)
        stats = self.model_stats(model.id)
        value = b.stats.success * stats.success / 0.97
        if b.state == "half_open":
            value *= 0.5
        if stats.stalled_until > time.monotonic():
            value *= 0.3
        return max(0.0, min(1.0, value))

    def tps(self, model: ModelSpec) -> float:
        measured = self.model_stats(model.id).tps
        return measured if measured else model.speed_tps

    def ttft(self, model: ModelSpec) -> float:
        measured = self.model_stats(model.id).ttft_ms
        return measured if measured else float(model.ttft_ms)

    def first_output(self, model: ModelSpec) -> float | None:
        """How soon this model usually shows its first thought or word (ms); None until it was measured."""
        return self.model_stats(model.id).first_ms

    # -- memory across restarts --------------------------------------------------
    def export(self) -> dict[str, dict[str, float]]:
        """What was measured, for the settings store: without it every restart forgets which models are quick,
        slow or hanging, and the next user finds out again."""
        now = time.time()
        out: dict[str, dict[str, float]] = {}
        for model_id, s in self.models.items():
            if not s.requests and not s.restored_at:
                continue
            entry = {"at": now if s.requests else s.restored_at, "success": round(s.success, 4)}
            for name in ("ttft_ms", "first_ms", "tps", "latency_ms"):
                value = getattr(s, name)
                if value is not None:
                    entry[name] = round(value, 1)
            if s.paused_until - time.monotonic() > 60:  # a used-up daily limit is still used up after a restart
                entry["paused_to"], entry["limit_hits"] = round(now + s.paused_until - time.monotonic()), s.limit_hits
            out[model_id] = entry
        return out

    def restore(self, saved: dict[str, dict[str, float]] | None) -> None:
        now = time.time()
        for model_id, entry in (saved or {}).items():
            try:
                at = float(entry.get("at") or 0)
                if now - at > REMEMBER_S or self.model_stats(model_id).requests:
                    continue
                s = self.model_stats(model_id)
                # Half-way back to the prior: an old run of bad luck shouldn't bury a model for days.
                s.success = (min(1.0, max(0.0, float(entry.get("success", 0.97)))) + 0.97) / 2
                for name in ("ttft_ms", "first_ms", "tps", "latency_ms"):
                    if entry.get(name) is not None:
                        setattr(s, name, float(entry[name]))
                left = min(86_400.0, float(entry.get("paused_to") or 0) - now)
                if left > 0:
                    s.paused_until, s.limit_hits = time.monotonic() + left, int(entry.get("limit_hits") or 0)
                s.restored_at = at
            except (TypeError, ValueError, AttributeError):
                continue

    # -- recording -----------------------------------------------------------
    def record_success(self, model: ModelSpec, latency_ms: float, ttft_ms: float | None, tps: float | None,
                       first_ms: float | None = None) -> str | None:
        b = self.breaker(model.provider_id)
        recovered = b.state != "closed"
        b.state, b.consecutive_failures, b.last_ok_at = "closed", 0, time.time()
        b.stats.ok(latency_ms, ttft_ms, tps)
        self.model_stats(model.id).ok(latency_ms, ttft_ms, tps, first_ms)
        return "recovered" if recovered else None

    def record_slow(self, model: ModelSpec, waited_ms: float) -> None:
        """A hedged request stopped waiting for this model: its first token takes at least that long."""
        stats = self.model_stats(model.id)
        current = stats.ttft_ms if stats.ttft_ms is not None else float(model.ttft_ms)
        stats.ttft_ms = max(current, current * (1 - _ALPHA * 2) + waited_ms * _ALPHA * 2)
        if stats.first_ms is not None:
            stats.first_ms = max(stats.first_ms, stats.first_ms * (1 - _ALPHA * 2) + waited_ms * _ALPHA * 2)
        if waited_ms >= SILENT_S * 1000:
            self.record_stall(model)

    def record_stall(self, model: ModelSpec) -> None:
        """The model sent nothing before its wait ran out. Its peers rank above it for a while so the next
        requests don't wait on it again; it stays available as a fallback, and one answer clears this.
        (Softer than a breaker, which would block the whole provider.)"""
        self.model_stats(model.id).stalled_until = time.monotonic() + STALL_DEMOTION_S

    def record_failure(self, model: ModelSpec, error: ProviderError) -> str | None:
        """Returns 'down' when this failure opened the circuit."""
        b = self.breaker(model.provider_id)
        b.last_error, b.last_error_at = f"{error.kind}: {error.message[:120]}", time.time()
        self.model_stats(model.id).fail()
        if error.kind in MODEL_PAUSE_S:
            stats, pause = self.model_stats(model.id), MODEL_PAUSE_S[error.kind]
            if error.kind == "model_quota":
                stats.limit_hits += 1
                if error.retry_after is not None:  # as long as it says, and longer each time that turns out to be too short
                    pause = min(86_400.0, max(error.retry_after, 60.0 * 5 ** min(stats.limit_hits - 1, 5)))
            elif error.kind == "model_busy":  # still busy when it was asked again: leave it alone for longer
                pause = min(MAX_BUSY_S, pause * 2 ** min(stats.busy_hits, 3))
                stats.busy_hits += 1
            stats.paused_until = time.monotonic() + pause
        if not error.provider_scoped:
            return None  # key or request problem, not a provider outage
        b.stats.fail()
        b.consecutive_failures += 1
        if b.state == "half_open" or b.consecutive_failures >= FAILURES_TO_OPEN:
            return self._open(b)
        return None

    def _open(self, b: Breaker) -> str:
        b.trips += 1
        cooldown = min(MAX_COOLDOWN_S, BASE_COOLDOWN_S * 2 ** min(b.trips - 1, 4))
        b.state, b.open_until = "open", time.monotonic() + cooldown
        return "down"

    def record_check(self, provider_id: str, ok: bool, message: str = "") -> str | None:
        b = self.breaker(provider_id)
        previous = b.last_check_ok
        b.last_check_ok = ok
        if ok:
            if b.state != "closed":
                b.state, b.consecutive_failures = "closed", 0
                return "recovered"
            return None
        b.last_error, b.last_error_at = f"health check: {message}"[:160], time.time()
        if previous is False and b.state == "closed":  # two failed checks in a row
            return self._open(b)
        if b.state == "half_open":
            return self._open(b)
        return None

    def status(self, provider_id: str) -> str:
        """operational | degraded | down | disabled"""
        if provider_id in self.killed:
            return "disabled"
        b = self.breaker(provider_id)
        if b.state == "open":
            return "down"
        if b.state == "half_open" or b.stats.success < 0.85 or b.last_check_ok is False:
            return "degraded"
        return "operational"

    def snapshot(self, provider_id: str) -> dict:
        b = self.breaker(provider_id)
        return {
            "state": b.state,
            "status": self.status(provider_id),
            "success_rate": round(b.stats.success, 3),
            "latency_ms": round(b.stats.latency_ms) if b.stats.latency_ms else None,
            "requests": b.stats.requests,
            "failures": b.stats.failures,
            "cooldown_s": max(0, int(b.open_until - time.monotonic())) if b.state == "open" else 0,
            "last_error": b.last_error,
            "last_error_at": b.last_error_at or None,
            "last_ok_at": b.last_ok_at or None,
            "killed": provider_id in self.killed,
        }


health = HealthMonitor()
