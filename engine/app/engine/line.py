"""The waiting line: how many requests one engine works on at the same time, and who is next when it is full.

Without a limit a rush makes everybody slow at once. With it, some answer at full speed while the others wait a
moment, told how many are before them. Paid plans go first, but nobody is passed over for long: every
PATIENCE_S of waiting counts as much as one step up in plan.
"""
from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from ..config import settings

PATIENCE_S = 20.0
MAX_WAIT_S = 90.0
_order = itertools.count()


class TooBusy(Exception):
    """Waited as long as is reasonable, and still no place."""


class _Waiting:
    def __init__(self, priority: int) -> None:
        self.priority, self.since, self.order = priority, time.monotonic(), next(_order)
        self.turn: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def rank(self, now: float) -> tuple[float, int]:
        return (-(self.priority + (now - self.since) / PATIENCE_S), self.order)


class Line:
    def __init__(self) -> None:
        self.working = 0
        self.waiting: list[_Waiting] = []

    @property
    def places(self) -> int:
        return max(1, settings.max_jobs)

    def _next(self) -> None:
        while self.waiting and self.working < self.places:
            now = time.monotonic()
            one = min(self.waiting, key=lambda w: w.rank(now))
            self.waiting.remove(one)
            if not one.turn.done():
                self.working += 1
                one.turn.set_result(None)

    def leave(self) -> None:
        self.working -= 1
        self._next()

    async def enter(self, priority: int, em: Any = None) -> float:
        """Returns once there is a place, with the seconds waited. Every enter() needs one leave()."""
        if self.working < self.places and not self.waiting:
            self.working += 1
            return 0.0
        me = _Waiting(priority)
        self.waiting.append(me)
        told = -1
        try:
            while not me.turn.done():
                now = time.monotonic()
                if now - me.since >= MAX_WAIT_S:
                    raise TooBusy
                ahead = sum(1 for w in self.waiting if w is not me and w.rank(now) < me.rank(now))
                if em is not None and ahead != told:
                    told = ahead
                    em.step("waiting", "It's busy right now. You're next…" if ahead == 0
                            else f"It's busy right now. {ahead} {'request is' if ahead == 1 else 'requests are'} before yours…")
                await asyncio.wait({me.turn}, timeout=min(1.0, max(0.05, MAX_WAIT_S - (now - me.since))))
            return time.monotonic() - me.since
        except BaseException:
            if me in self.waiting:
                self.waiting.remove(me)
            elif me.turn.done() and not me.turn.cancelled():
                self.leave()  # the place came at the very moment it was stopped: pass it on
            raise

    @asynccontextmanager
    async def resting(self) -> AsyncIterator[None]:
        """While a request waits for a person (Allow / Deny), somebody else can use its place."""
        if self.working <= 0:  # not in the line at all (tests, jobs outside a chat)
            yield
            return
        self.leave()
        try:
            yield
        finally:
            self.working += 1  # straight on: it has already waited its turn


line = Line()
