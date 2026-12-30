"""Executor: run one model call with automatic failover.

For each attempt it takes the next healthy candidate, leases a key from that
provider's pool and streams. If a streamed answer stays silent too long, a backup on
another provider starts in parallel and whichever produces output first keeps the
lane (hedged request; HEDGE_REQUESTS=off turns it off). On failure:
  * key problems (401/402/403/429)  -> the key cools down or is parked; the same model
    is retried with the next key in the pool (doesn't count as a model switch)
  * provider problems (5xx/timeout/network) -> circuit breaker is updated and the next
    best model (usually on another provider) takes over immediately; retries on the
    same provider use exponential backoff with jitter
  * bad request / model not found -> next model, no health penalty; the provider's key stays
    in play for its other models (a retired model says nothing about the key)
  * refusals are returned as-is, never re-routed to another provider
Up to `max_attempts` models, always within the request's time budget. Raw provider
errors never reach the browser: the UI gets a friendly reason ("it hit a rate limit").

`exclusive=True` is for a model the user picked: no other model may step in. Other keys
of the same provider can still take over, and a passing error (outage, timeout, dropped
connection) gets one retry of the same model.

`local_last_resort=True` (Auto) keeps models on this computer for the very end: they're slow on
most machines and loading one can make the whole computer lag. One local try still comes after
the attempt budget is spent, when there's time left and enough free memory to load it.

`patient=True` (on by default together with local_last_resort): when nobody is left, wait a few seconds for
a model that is only busy or over its limit per minute, instead of failing the whole request at once.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from dataclasses import dataclass, field, replace
from typing import Any

from ..config import settings
from ..providers.base import GenerateRequest, ImageResult, ModelSpec, ProviderError, Usage
from ..providers.health import health
from ..providers.keys import KeyState
from ..providers.ollama import fits_in_memory
from ..providers.registry import SHORT_REST_S, registry
from .context import ChatContext, UsageRecord, spawn
from .events import Emitter
from .prompts import personalize
from .router import Candidate
from .thinking import THINK_FIRST, ThinkSplitter, wants_think_first

log = logging.getLogger("engine.executor")

IDLE_TIMEOUT_S = 60.0
# Spoken to the Lumisk app: someone is waiting, so a model that goes quiet is given up on sooner and the next one tries.
VOICE_FIRST_S, VOICE_FIRST_THINKING_S, VOICE_IDLE_S = 25.0, 45.0, 25.0
AT_THE_DOOR = {"payment", "auth", "not_found", "unaffordable", "model_quota", "model_busy"}
PASSING = {"timeout", "network"}  # the connection stalled: nothing wrong with the model itself
SECOND_TRY_WAIT_S = 2.0
FREE_SKIPS = 8  # empty or rejected accounts and models the account doesn't have, which don't use up one of the request's model attempts
MAX_BACKUPS = 3  # for one silent model: a backup that fails outright is replaced by the next one
PATIENT_WAITS = 3  # nobody is left: wait this many times for a model that is only taking a short break
PATIENT_MAX_S = 40.0  # never longer than this at once
BUSY_WAIT_S = 10.0  # how long a busy model is really left alone then (its pause is our guess, a key's limit is a fact)
WORTH_WAITING = {"rate_limit", "model_busy", "server"}
BUILD_ROLES = {"coder", "builder", "editor", "polisher"}
BUILD_HEDGE_S = 25.0
HEDGE_MIN_S = 3.5  # a model known to start within a second gets a backup this soon when it goes quiet
HEDGE_MAX_S = 30.0  # a model that once took long to start never makes a backup wait longer than this


@dataclass
class ExecResult:
    text: str
    model: ModelSpec
    thinking: str
    finish_reason: str | None
    ttft_ms: int | None
    latency_ms: int
    attempts: int
    usage: Usage
    cost_usd: float
    first_ms: int | None = None  # first thought or word, whichever came first


class AllModelsFailed(Exception):
    def __init__(self, last_error: ProviderError | None, tried: int,
                 failures: list[tuple[ModelSpec, ProviderError]] | None = None):
        super().__init__("all models failed")
        self.last_error = last_error
        self.tried = tried
        self.failures = failures or []  # (model, error) for every failed attempt, oldest first


class _Lost(Exception):
    """This attempt lost the race to a parallel backup. Not a failure."""


@dataclass
class _Try:
    """One model call in flight: the candidate, its adapter and the leased key."""

    cand: Candidate
    adapter: Any
    key: KeyState | None
    name: str = "primary"
    started: float = field(default_factory=time.monotonic)


class _Gate:
    """Attempts may race for one lane; the first to produce output owns it and the other is cancelled."""

    def __init__(self, primary: ModelSpec) -> None:
        self.primary = primary
        self.owner: str | None = None
        self.tasks: dict[str, asyncio.Task[ExecResult]] = {}

    def claim(self, name: str) -> bool:
        if self.owner is None:
            self.owner = name
            for other, task in self.tasks.items():
                if other != name:
                    task.cancel()
        return self.owner == name


def model_public(model: ModelSpec) -> dict:
    return {
        "id": model.id,
        "name": model.display_name,
        "provider": registry.provider_name(model.provider_id),
        "is_mock": model.is_mock,
        "is_local": model.is_local,
    }


class Executor:
    def __init__(self, ctx: ChatContext, em: Emitter):
        self.ctx = ctx
        self.em = em
        self._reasoning_buffer: list[str] = []
        self._empty: dict[str, set[str]] = {}  # provider -> its models that said "free limit used up" in this request
        self._reasoning_flushed = 0.0

    # ------------------------------------------------------------------ public
    async def run(
        self,
        req: GenerateRequest,
        candidates: list[Candidate],
        *,
        lane: str = "main",
        stream: bool = True,
        announce: bool = True,
        max_attempts: int = 3,
        exclusive: bool = False,
        local_last_resort: bool = False,
        patient: bool | None = None,
    ) -> ExecResult:
        tried: set[str] = set()
        bad_keys: set[str] = set()
        retried: set[str] = set()
        budget = max_attempts
        rotations = 0
        skips = 0
        attempts = 0
        last_error: ProviderError | None = None
        failed_attempts: list[tuple[ModelSpec, ProviderError]] = []
        previous: ModelSpec | None = None
        reserve_local = local_last_resort and not exclusive
        second_try = not exclusive
        waits = PATIENT_WAITS if (local_last_resort if patient is None else patient) and not exclusive else 0
        waited: set[str] = set()

        while self.ctx.remaining() > 1:
            if not exclusive:  # go straight to what the account's remaining credit can pay for
                tried |= {c.model.id for c in candidates if not registry.affordable(c.model, req.max_tokens)}
            primary = self._next_try(candidates, tried, bad_keys, exclusive, skip_local=reserve_local) if attempts < budget else None
            if primary is None and reserve_local:
                reserve_local = False  # the cloud is exhausted: one try on this computer, if there's time for it
                locals_ = [c for c in candidates if c.model.is_local]
                primary = self._next_try(locals_, tried, bad_keys) if locals_ and self.ctx.remaining() > 20 else None
                if primary is not None:
                    budget = max(budget, attempts + 1)
            if primary is None and second_try and self.ctx.remaining() > 45:
                # Nobody is left and a connection merely stalled (with one or two providers that happens to all of
                # them at once): those get one more try before the request fails.
                second_try = False
                again = {m.id for m, err in failed_attempts if err.kind in PASSING}
                if again:
                    await asyncio.sleep(SECOND_TRY_WAIT_S)
                    tried -= again
                    budget = max(budget, attempts + len(again))
                    primary = self._next_try([c for c in candidates if c.model.id in again], tried, bad_keys, skip_local=True)
            if primary is None and waits:
                waits -= 1
                primary = await self._wait_for_one(candidates, failed_attempts, waited)
                budget = max(budget, attempts + 1)
            if primary is None:
                break
            model = primary.cand.model
            attempts += 1

            if previous is None:
                if announce:
                    self.em.emit("model_selected", model=model_public(model), role=req.role, lane=lane,
                                 reason=primary.cand.reason, score=round(primary.cand.score, 3))
            elif previous.id == model.id and last_error is not None and not last_error.key_scoped:
                self._retrying(model, last_error, lane, stream)
            elif previous.id != model.id or last_error is None or not last_error.key_scoped:
                self._switched(previous, model, last_error, lane, req.role, stream)
            self.ctx.use_model(model.id)

            owner, result, failures = await self._race(primary, req, lane, stream, attempts, candidates, tried,
                                                       bad_keys, exclusive)
            for attempt, err in failures:
                last_error = err
                failed = attempt.cand.model
                failed_attempts.append((failed, err))
                self._on_failure(failed, attempt.key, req, err, attempt.started)
                if err.kind == "model_quota" or (err.kind == "model_busy" and failed.provider_id == "google"):  # Gemini's models are busy together
                    self._empty.setdefault(failed.provider_id, set()).add(failed.id)
                if attempt.key is not None and err.key_scoped and registry.key_scope(failed, err) is None:
                    bad_keys.add(attempt.key.id)  # only the key's own problems rule the key out
                rotate = (attempt is primary and err.key_scoped and rotations < 2
                          and registry.keys.count_usable(failed.provider_id, bad_keys, free=failed.is_free) > 0)
                if rotate:
                    rotations += 1
                    budget += 1
                elif (exclusive and attempt is primary and failed.id not in retried
                      and (err.provider_scoped or err.kind in ("unknown", "model_busy", "empty"))):
                    retried.add(failed.id)  # the picked model gets a second chance after a passing error
                    budget += 1
                else:
                    tried.add(failed.id)
                    if attempt is primary and err.kind in AT_THE_DOOR and skips < FREE_SKIPS:
                        skips += 1  # refused at the door within a second: the model itself was never tried
                        budget += 1
            if owner is not None and result is not None:
                self._succeeded(owner, req, result)
                return result
            if failures:
                # The UI last showed whichever model owned the lane.
                previous = next((a.cand.model for a, _ in failures if a.name != "primary" and self.em.lane_text(lane)), model)
                await self._backoff(failures[-1][1], model, candidates, tried, attempts, exclusive)

        raise AllModelsFailed(last_error, attempts, failed_attempts)

    # ------------------------------------------------------------ racing
    def _try_for(self, cand: Candidate, bad_keys: set[str]) -> _Try | None:
        spec = registry.providers.get(cand.model.provider_id)
        adapter = registry.adapters.get(cand.model.provider_id)
        if spec is None or adapter is None:
            return None
        key: KeyState | None = None
        if spec.requires_key:
            key = registry.keys.acquire(spec.id, exclude=bad_keys, free=cand.model.is_free)
            if key is None:
                return None
        return _Try(cand, adapter, key)

    def _others_first(self, candidates: list[Candidate]) -> list[Candidate]:
        """Two models of a provider said their free limit is used up: its other models are most likely empty too, so
        everyone else goes first (models on this computer stay last)."""
        empty = {p for p, models in self._empty.items() if len(models) >= 2}
        return sorted(candidates, key=lambda c: (c.model.is_local, c.model.provider_id in empty)) if empty else candidates

    def _next_try(self, candidates: list[Candidate], tried: set[str], bad_keys: set[str],
                  exclusive: bool = False, *, skip_local: bool = False) -> _Try | None:
        for cand in candidates if exclusive else self._others_first(candidates):
            model = cand.model
            # A model the user picked is tried even while its circuit breaker is open: there's no other.
            if model.id in tried or (not exclusive and not health.allow(model)):
                continue
            if model.is_local and not exclusive:
                if skip_local:
                    continue  # kept for the very end
                if not fits_in_memory(model):
                    self._low_memory(model)
                    tried.add(model.id)
                    continue
            attempt = self._try_for(cand, bad_keys)
            if attempt is not None:
                return attempt
            tried.add(model.id)
        return None

    async def _wait_for_one(self, candidates: list[Candidate], failures: list[tuple[ModelSpec, ProviderError]],
                            waited: set[str]) -> _Try | None:
        """Nobody can answer right now. Wait for the model that is back soonest and ask it; None when that takes
        too long. Each model is waited for once."""
        failed = {m.id: err.kind for m, err in failures}
        best: tuple[float, Candidate] | None = None
        for cand in candidates:
            m = cand.model
            if m.is_local or m.id in waited or failed.get(m.id, "server") not in WORTH_WAITING:
                continue
            own, left = health.wait_left(m), registry.wait_left(m)
            if left > SHORT_REST_S:
                continue
            if left > own:  # its key's limit: asking before that is over can't work
                delay = left + 0.5
            elif health.model_stats(m.id).limit_hits:
                delay = own  # its own limit per minute: the same
            else:
                delay = max(min(own, BUSY_WAIT_S), 2.0 if m.id in failed else 0.0)
            if best is None or delay < best[0]:
                best = (delay, cand)
        if best is None or best[0] > PATIENT_MAX_S or self.ctx.remaining() - best[0] < 20:
            return None
        delay, cand = best
        waited.add(cand.model.id)
        if delay >= 1:
            self.em.step("waiting", f"Every model is busy right now. Trying {cand.model.display_name} again in {round(delay)} seconds…")
        await asyncio.sleep(delay)
        return self._try_for(cand, set())

    def _low_memory(self, model: ModelSpec) -> None:
        """A local model wasn't loaded because this computer is short on free memory (it would lag)."""
        log.info("Not loading %s: not enough free memory on this computer", model.id)
        if not self.ctx.local_skipped:
            self.ctx.local_skipped = model.display_name
            self.em.step("skipped", f"Not loading {model.display_name}: this computer is low on free memory, "
                                    "and loading it would slow everything down.")

    def _hedge_after(self, model: ModelSpec, role: str = "") -> float:
        """How long a model may stay silent before a backup starts in parallel."""
        wait = settings.hedge_after_s
        if role in BUILD_ROLES and wait >= 5:
            wait = max(wait, BUILD_HEDGE_S)  # a page takes a minute or more to write: the better model is worth the wait
        elif (first := health.first_output(model)) is not None and not model.is_local:
            # Measured: thinking models show their thoughts, so silence well past the usual start means trouble.
            return min(HEDGE_MAX_S, max(min(wait, HEDGE_MIN_S), first / 1000 * 2.5))
        if "reasoning" in model.capabilities:
            wait = max(wait, 10.0)  # thinking models are often quiet for a while
        if model.is_local:
            wait = max(wait, 12.0)
        return max(wait, min(HEDGE_MAX_S, health.ttft(model) / 1000 * 2.5))

    def _backup_for(self, primary: _Try, candidates: list[Candidate], tried: set[str], bad_keys: set[str]) -> _Try | None:
        """A healthy model to race a silent one: on another provider when there is one, else another model of
        the same provider (one model can hang while its siblings answer in seconds, and when the other
        providers are out of credit it's the only backup there is). Never a local model (likely slower
        still) and never a simulator standing in for a real model."""
        first = primary.cand.model
        siblings: list[Candidate] = []
        for cand in self._others_first(candidates):
            m = cand.model
            if m.id in tried or m.id == first.id or not health.allow(m):
                continue
            if m.is_local or (m.is_mock and not first.is_mock):
                continue
            if m.provider_id == first.provider_id:
                siblings.append(cand)
                continue
            backup = self._try_for(cand, bad_keys)
            if backup is not None:
                backup.name = "backup"
                return backup
        for cand in siblings:
            backup = self._try_for(cand, bad_keys)
            if backup is not None:
                backup.name = "backup"
                return backup
        return None

    async def _race(self, primary: _Try, req: GenerateRequest, lane: str, stream: bool, attempts: int,
                    candidates: list[Candidate], tried: set[str], bad_keys: set[str], exclusive: bool = False,
                    ) -> tuple[_Try | None, ExecResult | None, list[tuple[_Try, ProviderError]]]:
        """Run one attempt. If it stays silent too long, start a backup on another provider; the first
        to produce output keeps the lane and the other is cancelled. Returns (winner, result, failures).
        A model the user picked never gets a backup racing it."""
        gate = _Gate(primary.cand.model)
        tries = {"primary": primary}
        gate.tasks["primary"] = asyncio.create_task(self._attempt(primary, req, lane, stream, attempts, gate))
        failures: list[tuple[_Try, ProviderError]] = []
        hedge = stream and settings.hedge_requests and not exclusive
        hedge_at = primary.started + self._hedge_after(primary.cand.model, req.role) if hedge else None
        backups = 0
        try:
            while gate.tasks:
                timeout = None
                if hedge_at is not None and gate.owner is None:
                    timeout = max(0.0, hedge_at - time.monotonic())
                done, _ = await asyncio.wait(list(gate.tasks.values()), timeout=timeout,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    hedge_at = None  # a backup that fails is replaced below
                    if backups >= MAX_BACKUPS:
                        continue
                    # Models and keys that already failed in this race are out.
                    out = tried | {t.cand.model.id for t in tries.values()}
                    out_keys = bad_keys | {a.key.id for a, e in failures if a.key is not None and e.key_scoped
                                           and registry.key_scope(a.cand.model, e) is None}
                    backup = self._backup_for(primary, candidates, out, out_keys) if self.ctx.remaining() > 15 else None
                    if backup is not None:
                        backups += 1
                        backup.name = f"backup{backups}"
                        tries[backup.name] = backup
                        self.em.step("hedging", f"{primary.cand.model.display_name} is slow to start, so "
                                                f"{backup.cand.model.display_name} is answering in parallel…")
                        gate.tasks[backup.name] = asyncio.create_task(self._attempt(backup, req, lane, stream, attempts, gate))
                        # Both can be stuck: a backup that stays silent past its own usual start gets company too.
                        hedge_at = time.monotonic() + self._hedge_after(backup.cand.model, req.role)
                    continue
                for name, task in list(gate.tasks.items()):
                    if task not in done:
                        continue
                    del gate.tasks[name]
                    attempt = tries[name]
                    if task.cancelled():
                        continue  # lost the race
                    error = task.exception()
                    if error is None:
                        if name != "primary" and "primary" not in [a.name for a, _ in failures]:
                            health.record_slow(primary.cand.model, (time.monotonic() - primary.started) * 1000)
                        return attempt, task.result(), failures
                    if isinstance(error, _Lost):
                        continue
                    if isinstance(error, ProviderError):
                        failures.append((attempt, error))
                        if name != "primary" and gate.owner is None and hedge and backups < MAX_BACKUPS:
                            hedge_at = time.monotonic()  # the first model is still silent: try the next one now
                        continue
                    raise error
            return None, None, failures
        finally:
            leftovers = list(gate.tasks.values())
            for task in leftovers:
                task.cancel()
            if leftovers:
                await asyncio.gather(*leftovers, return_exceptions=True)

    def _retrying(self, model: ModelSpec, error: ProviderError, lane: str, stream: bool) -> None:
        """The same model takes a second try (a model the user picked); clear what it wrote so far."""
        if stream and self.em.lane_text(lane):
            self.em.replace("", lane)
        self.em.step("retrying", f"{model.display_name} {error.predicate}. Trying it once more…")

    def _switched(self, old: ModelSpec, new: ModelSpec, error: ProviderError | None, lane: str, role: str,
                  stream: bool, kind: str | None = None) -> None:
        """Tell the UI another model took over this lane (and clear what the old one wrote)."""
        reset = bool(stream and self.em.lane_text(lane))
        if reset:
            self.em.reset_lane(lane)
        probe = error or ProviderError(kind or "unknown")
        reason = probe.friendly if (error or kind) else "it was unavailable"
        self.em.emit("fallback", **{"from": model_public(old), "to": model_public(new), "reason": reason,
                                    "reset": reset, "lane": lane, "role": role})
        self.ctx.fallbacks.append({"from": old.display_name, "to": new.display_name, "reason": reason, "role": role})
        if kind == "slow":
            self.em.step("switching", f"{new.display_name} answered first ({old.display_name} was slow to start).")
        else:
            said = probe.predicate if (error or kind) else "was unavailable"
            self.em.step("switching", f"{old.display_name} {said}. Switching to {new.display_name}…")

    def _succeeded(self, attempt: _Try, req: GenerateRequest, result: ExecResult) -> None:
        model = result.model
        if attempt.key is not None:
            registry.keys.report_success(attempt.key, free=model.is_free)
            if not model.is_free:
                registry.forget_quota(attempt.key)
        tps = None
        gen_s = (result.latency_ms - (result.ttft_ms or 0)) / 1000
        if result.usage.output_tokens and gen_s > 0.5:
            tps = result.usage.output_tokens / gen_s
        if health.record_success(model, result.latency_ms, result.ttft_ms, tps, result.first_ms) == "recovered":
            spawn(registry.record_event(model.provider_id, "recovered", f"{model.display_name} answered again"))
        self._record(model, req.role, result.usage, result.cost_usd, result.latency_ms, result.ttft_ms, True)

    async def run_image(self, prompt: str, candidates: list[Candidate], max_attempts: int = 3) -> tuple[ImageResult, ModelSpec]:
        """Image generation with the same failover rules (no streaming)."""
        tried: set[str] = set()
        bad_keys: set[str] = set()
        attempts = 0
        last_error: ProviderError | None = None
        previous: ModelSpec | None = None
        while attempts < max_attempts and self.ctx.remaining() > 1:
            cand = next((c for c in candidates if c.model.id not in tried and health.allow(c.model)), None)
            if cand is None:
                break
            model = cand.model
            spec = registry.providers.get(model.provider_id)
            adapter = registry.adapters.get(model.provider_id)
            if spec is None or adapter is None:
                tried.add(model.id)
                continue
            key = registry.keys.acquire(spec.id, exclude=bad_keys) if spec.requires_key else None
            if spec.requires_key and key is None:
                tried.add(model.id)
                continue
            attempts += 1
            if previous is None:
                self.em.emit("model_selected", model=model_public(model), role="image", lane="main",
                             reason=cand.reason, score=round(cand.score, 3))
            else:
                reason = last_error.friendly if last_error else "it was unavailable"
                self.em.emit("fallback", **{"from": model_public(previous), "to": model_public(model), "reason": reason,
                                            "reset": False, "lane": "main", "role": "image"})
                self.ctx.fallbacks.append({"from": previous.display_name, "to": model.display_name, "reason": reason, "role": "image"})
                said = last_error.predicate if last_error else "was unavailable"
                self.em.step("switching", f"{previous.display_name} {said}. Switching to {model.display_name}…")
            self.ctx.use_model(model.id)
            started = time.monotonic()
            try:
                image = await asyncio.wait_for(
                    adapter.generate_image(model, prompt, key.secret if key else None),
                    timeout=max(5.0, min(120.0, self.ctx.remaining())),
                )
            except (ProviderError, asyncio.TimeoutError) as exc:
                err = exc if isinstance(exc, ProviderError) else ProviderError("timeout", "image took too long")
                last_error = err
                self._on_failure(model, key, GenerateRequest(messages=[], role="image"), err, started)
                if key is not None:
                    bad_keys.add(key.id)
                tried.add(model.id)
                previous = model
                continue
            latency = int((time.monotonic() - started) * 1000)
            if key is not None:
                registry.keys.report_success(key)
            if health.record_success(model, latency, None, None) == "recovered":
                spawn(registry.record_event(model.provider_id, "recovered", f"{model.display_name} answered again"))
            self._record(model, "image", Usage(input_tokens=len(prompt) // 4), model.cost(0, 0, images=1), latency, None, True)
            return image, model
        raise AllModelsFailed(last_error, attempts)

    # ----------------------------------------------------------------- attempt
    async def _attempt(self, attempt: _Try, req: GenerateRequest, lane: str, stream: bool, attempts: int,
                       gate: _Gate) -> ExecResult:
        model, adapter, key, started = attempt.cand.model, attempt.adapter, attempt.key, attempt.started
        system = personalize(req.system, model=model.display_name, tz=self.ctx.tz,
                             instructions=self.ctx.instructions, role=req.role,
                             project=self.ctx.project_instructions, style=self.ctx.style,
                             skills=self.ctx.skill_blocks, brief=self.ctx.task_brief)
        if system and wants_think_first(model, req.role, req.intent, req.difficulty):
            system += "\n\n" + THINK_FIRST
        req = replace(req, system=system, metadata={**req.metadata, "reason": attempt.cand.reason})
        ttft: float | None = None
        first: float | None = None
        claimed = False
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        splitter = ThinkSplitter()
        usage: Usage | None = None
        finish: str | None = None
        if model.is_local:
            first_wait = 240.0  # loading into memory comes first
        elif "reasoning" in model.capabilities:
            first_wait = 150.0  # thinking models can stay quiet for a long while
        else:  # a healthy model starts within seconds; very long prompts take a little longer to read
            prompt_chars = len(req.system or "") + sum(len(str(m.get("content", ""))) for m in req.messages)
            first_wait = min(120.0, 45.0 + prompt_chars / 16_000)
        hurry = bool(getattr(self.ctx, "spoken", False)) and not model.is_local
        idle = VOICE_IDLE_S if hurry else IDLE_TIMEOUT_S
        if hurry:
            first_wait = min(first_wait, VOICE_FIRST_THINKING_S if "reasoning" in model.capabilities else VOICE_FIRST_S)
        agen = adapter.generate(model, req, key.secret if key else None)
        try:
            while True:
                remaining = self.ctx.remaining()
                if remaining <= 0:
                    raise ProviderError("timeout", "request time budget exceeded")
                limit = first_wait if ttft is None else idle
                wait = min(limit, remaining)
                try:
                    chunk = await asyncio.wait_for(agen.__anext__(), timeout=wait)
                except StopAsyncIteration:
                    break
                except asyncio.TimeoutError:
                    if wait < limit:  # the whole request's time ran out, not this model's patience
                        raise ProviderError("timeout", "the request ran out of time") from None
                    raise ProviderError("timeout", f"no data for {int(wait)}s") from None
                if (chunk.text or chunk.thinking) and not claimed:
                    first = (time.monotonic() - started) * 1000
                    if not gate.claim(attempt.name):
                        raise _Lost()
                    claimed = True
                    if attempt.name != "primary":  # the backup answered first: it takes over the lane
                        self.ctx.use_model(model.id)
                        self._switched(gate.primary, model, None, lane, req.role, stream, kind="slow")
                thought, answer = splitter.feed(chunk.text) if chunk.text else ("", "")
                thought = (chunk.thinking or "") + thought
                if thought:
                    thinking_parts.append(thought)
                    if stream and lane == "main":
                        self._reasoning(thought)
                if answer:
                    if ttft is None:
                        ttft = (time.monotonic() - started) * 1000
                    text_parts.append(answer)
                    if stream:
                        self.em.token(answer, lane)
                if chunk.usage is not None:
                    usage = chunk.usage
                if chunk.finish_reason:
                    finish = chunk.finish_reason
        except ProviderError as err:
            err.partial_chars = sum(map(len, text_parts))  # type: ignore[attr-defined]
            raise
        finally:
            with contextlib.suppress(Exception):
                await agen.aclose()
        thought, answer = splitter.flush()
        if thought:
            thinking_parts.append(thought)
            if stream and lane == "main":
                self._reasoning(thought)
        if answer:
            if ttft is None:
                ttft = (time.monotonic() - started) * 1000
            text_parts.append(answer)
            if stream:
                self.em.token(answer, lane)
        self._flush_reasoning(force=True)

        text = "".join(text_parts)
        if not text.strip() and finish != "refusal":
            # Thought until its output limit ran out, or sent nothing at all: this model's problem, not its provider's.
            raise ProviderError("empty", "empty response")
        latency_ms = int((time.monotonic() - started) * 1000)
        if usage is None:  # provider didn't report usage: estimate (~4 chars per token)
            prompt_chars = len(req.system or "") + sum(len(str(m.get("content", ""))) for m in req.messages)
            usage = Usage(input_tokens=prompt_chars // 4, output_tokens=max(1, len(text) // 4))
        cost = model.cost(int(usage.billable_input()), usage.output_tokens)
        return ExecResult(text, model, "".join(thinking_parts), finish, int(ttft) if ttft is not None else None,
                          latency_ms, attempts, usage, cost, int(first) if first is not None else None)

    # ----------------------------------------------------------------- helpers
    def _on_failure(self, model: ModelSpec, key: KeyState | None, req: GenerateRequest, err: ProviderError, started: float) -> None:
        log.info("Model %s failed (%s): %s", model.id, err.kind, err.message)
        latency = int((time.monotonic() - started) * 1000)
        # A stream that died midway was still billed by the provider: estimate what it used.
        partial = int(getattr(err, "partial_chars", 0) or 0)
        usage: Usage | None = None
        cost = 0.0
        if partial:
            prompt_chars = len(req.system or "") + sum(len(str(m.get("content", ""))) for m in req.messages)
            usage = Usage(input_tokens=prompt_chars // 4, output_tokens=max(1, partial // 4))
            cost = model.cost(usage.input_tokens, usage.output_tokens)
        self._record(model, req.role, usage, cost, latency, None, False, err.kind)
        if err.kind == "timeout" and not partial:
            health.record_stall(model)  # silent the whole time: don't make the next requests wait on it first
        if key is not None and err.key_scoped:
            scope = registry.key_scope(model, err)
            change = registry.keys.report_failure(key, err, scope=scope)
            if change in ("quota", "invalid"):
                registry.remember_quota(key, scope, "payment" if err.kind == "payment" else change)
            if change:
                spawn(registry.record_event(model.provider_id, f"key_{change}", f"Key {key.label}: {err.message}", key.id))
        if health.record_failure(model, err) == "down":
            spawn(registry.record_event(model.provider_id, "down", f"{model.display_name}: {err.kind} {err.message}"))
        if (tokens := err.affordable_tokens) is not None:
            registry.learn_balance(model, tokens)
        if err.kind == "not_found":
            registry.retire(model.id)  # retired or not on this account: hidden for days, even across restarts

    async def _backoff(self, err: ProviderError, model: ModelSpec, candidates: list[Candidate], tried: set[str],
                       attempts: int, exclusive: bool = False) -> None:
        if err.key_scoped or not (err.provider_scoped or exclusive):
            return
        nxt = next((c for c in candidates if c.model.id not in tried and (exclusive or health.allow(c.model))), None)
        if nxt is not None and nxt.model.provider_id == model.provider_id:
            delay = min(3.0, 0.4 * 2 ** (attempts - 1)) * random.uniform(0.5, 1.0)  # exponential backoff + jitter
            await asyncio.sleep(min(delay, max(0.0, self.ctx.remaining() - 1)))

    def _record(self, model: ModelSpec, role: str, usage: Usage | None, cost: float, latency_ms: int,
                ttft_ms: int | None, success: bool, error_kind: str | None = None) -> None:
        self.ctx.usage.append(UsageRecord(
            model_id=model.id, provider_id=model.provider_id, role=role,
            input_tokens=usage.input_tokens if usage else 0, output_tokens=usage.output_tokens if usage else 0,
            cost_usd=cost, latency_ms=latency_ms, ttft_ms=ttft_ms, success=success, error_kind=error_kind,
        ))

    def _reasoning(self, text: str) -> None:
        self._reasoning_buffer.append(text)
        self._flush_reasoning()

    def _flush_reasoning(self, force: bool = False) -> None:
        if not self._reasoning_buffer:
            return
        now = time.monotonic()
        if not force and now - self._reasoning_flushed < 0.25 and sum(map(len, self._reasoning_buffer)) < 240:
            return
        chunk = "".join(self._reasoning_buffer)
        self._reasoning_buffer.clear()
        self._reasoning_flushed = now
        self.em.emit("thinking", stage="reasoning", text="Reasoning…", reasoning=chunk, ms=self.em.elapsed_ms())
