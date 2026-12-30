"""Lumisk Link: jobs the agent sends to a user's own computer, and the approvals they wait for.

A paired computer runs Lumisk Link (companion/lumisk-link.mjs). It long-polls the engine for jobs, runs
each one itself (inside the folders and abilities its owner allowed there) and posts the result back.
The engine never connects to the computer and never runs anything on it directly.

Risky actions wait for the owner's answer in the chat (Allow / Deny), so they can approve from any of
their devices. Everything here is in memory: a restart drops queued jobs and pairing codes (both are
short-lived), and devices reappear on their next poll. Online, where several engines share the work, the async
methods go through the database instead (link_relay.py), and `sync` first loads who is online.
"""
from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from . import link_relay
from .config import settings

PAIR_TTL_S = 600  # a pairing code works for 10 minutes, once
ONLINE_S = 45  # Lumisk Link polls about every 25 s
JOB_TIMEOUT_S = 150.0
APPROVAL_TIMEOUT_S = 300.0
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I


@dataclass
class LiveDevice:
    id: str
    user_id: str
    name: str
    platform: str
    report: dict[str, Any]
    full_access: bool = False
    last_poll: float = 0.0
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "platform": self.platform, "folders": self.folders,
                "abilities": self.abilities, "full_access": self.full_access}

    @property
    def folders(self) -> list[str]:
        return [str(f) for f in (self.report.get("folders") or [])][:20]

    @property
    def abilities(self) -> dict[str, bool]:
        raw = self.report.get("abilities") or {}
        return {k: bool(raw.get(k, False)) for k in ("files", "terminal", "control")}

    @property
    def hands(self) -> bool:
        return bool(self.report.get("hands"))


@dataclass
class _Approval:
    user_id: str
    conversation_id: str
    device_id: str
    action: str
    future: asyncio.Future


class Hub:
    def __init__(self) -> None:
        self.codes: dict[str, tuple[str, float, bool]] = {}  # code -> (user, expires, full access)
        self.devices: dict[str, LiveDevice] = {}
        self.jobs: dict[str, tuple[str, asyncio.Future]] = {}
        self.approvals: dict[str, _Approval] = {}
        self.allowed: set[tuple[str, str, str]] = set()  # (conversation, device, action) the user allowed for the chat

    # ------------------------------------------------------------- pairing
    def new_code(self, user_id: str, full_access: bool = False) -> str:
        now = time.monotonic()
        self.codes = {c: v for c, v in self.codes.items() if v[1] > now and v[0] != user_id}
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
        self.codes[code] = (user_id, now + PAIR_TTL_S, full_access)
        return code

    async def make_code(self, user_id: str) -> str:
        code = self.new_code(user_id)
        if settings.hosted:
            self.codes.pop(code, None)
            await link_relay.save_code(code, user_id, False, PAIR_TTL_S)
        return code

    async def redeem_code(self, code: str) -> tuple[str, bool] | None:
        if settings.hosted:
            return await link_relay.use_code("".join(ch for ch in code.upper() if ch.isalnum()))
        return self.use_code(code)

    def use_code(self, code: str) -> tuple[str, bool] | None:
        """(the user who asked for the code, whether they gave the computer full access), or None."""
        key = "".join(ch for ch in code.upper() if ch.isalnum())
        entry = self.codes.pop(key, None)
        if entry is None or entry[1] < time.monotonic():
            return None
        return entry[0], entry[2]

    # ------------------------------------------------------------- presence
    async def sync(self, user_id: str) -> None:
        """Online: what the other engines know about this person's computers and answers. Elsewhere: nothing to do."""
        if not settings.hosted:
            return
        found, allowed = await link_relay.state_of(user_id)
        here = {d.id for d, _ in found}
        for device_id in [i for i, live in self.devices.items() if live.user_id == user_id and i not in here]:
            del self.devices[device_id]
        for d, age in found:
            self.seen(d.id, d.user_id, d.name, d.platform, d.report or {}, d.full_access).last_poll = time.monotonic() - age
        self.allowed |= allowed

    async def forget_everywhere(self, device_id: str) -> None:
        self.forget(device_id)
        if settings.hosted:
            await link_relay.forget_jobs(device_id)

    def seen(self, device_id: str, user_id: str, name: str, platform: str, report: dict[str, Any],
             full_access: bool = False) -> LiveDevice:
        live = self.devices.get(device_id)
        if live is None:
            live = LiveDevice(device_id, user_id, name, platform, report)
            self.devices[device_id] = live
        live.name, live.platform, live.report = name, platform, report or live.report
        live.full_access = full_access
        live.last_poll = time.monotonic()
        return live

    def touch(self, device_id: str) -> None:
        """A poll just ended: still online, but never brings back a computer removed while it was polling."""
        live = self.devices.get(device_id)
        if live is not None:
            live.last_poll = time.monotonic()

    def online(self, user_id: str) -> list[LiveDevice]:
        """The user's computers that polled recently, most recent first."""
        now = time.monotonic()
        found = [d for d in self.devices.values() if d.user_id == user_id and now - d.last_poll < ONLINE_S]
        return sorted(found, key=lambda d: d.last_poll, reverse=True)

    def is_online(self, device_id: str) -> bool:
        live = self.devices.get(device_id)
        return bool(live and time.monotonic() - live.last_poll < ONLINE_S)

    def forget(self, device_id: str) -> None:
        self.devices.pop(device_id, None)
        for job_id, (owner, future) in list(self.jobs.items()):
            if owner == device_id and not future.done():
                future.set_result({"ok": False, "output": "This computer was disconnected from Lumisk."})

    # ------------------------------------------------------------- jobs
    async def run(self, device_id: str, action: str, args: dict[str, Any], timeout: float = JOB_TIMEOUT_S) -> dict[str, Any]:
        if settings.hosted:
            return await link_relay.run(device_id, action, args, timeout)
        live = self.devices.get(device_id)
        if live is None:
            return {"ok": False, "output": "That computer isn't connected right now."}
        job_id = secrets.token_hex(8)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.jobs[job_id] = (device_id, future)
        await live.queue.put({"id": job_id, "action": action, "args": args})
        try:
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            return {"ok": False, "output": "The computer didn't answer in time. Is Lumisk Link still running there?"}
        finally:
            self.jobs.pop(job_id, None)

    async def next_job(self, device_id: str, wait: float) -> dict[str, Any] | None:
        if settings.hosted:
            return await link_relay.next_job(device_id, wait)
        live = self.devices.get(device_id)
        if live is None:
            return None
        while True:
            try:
                job = await asyncio.wait_for(live.queue.get(), wait)
            except asyncio.TimeoutError:
                return None
            if job["id"] in self.jobs:  # skip jobs whose caller already gave up
                return job

    async def deliver(self, device_id: str, job_id: str, result: dict[str, Any]) -> bool:
        return await link_relay.finish(device_id, job_id, result) if settings.hosted else self.finish(device_id, job_id, result)

    def finish(self, device_id: str, job_id: str, result: dict[str, Any]) -> bool:
        entry = self.jobs.get(job_id)
        if entry is None or entry[0] != device_id or entry[1].done():
            return False
        entry[1].set_result(result)
        return True

    # ------------------------------------------------------------- approvals
    def pre_approved(self, conversation_id: str, device_id: str, action: str) -> bool:
        return (conversation_id, device_id, action) in self.allowed

    async def ask(self, user_id: str, conversation_id: str, device_id: str, action: str) -> str:
        approval_id = self.open_approval(user_id, conversation_id, device_id, action)
        if settings.hosted:
            await link_relay.ask(approval_id, user_id, conversation_id, device_id, action)
        return approval_id

    def open_approval(self, user_id: str, conversation_id: str, device_id: str, action: str) -> str:
        approval_id = secrets.token_hex(8)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.approvals[approval_id] = _Approval(user_id, conversation_id, device_id, action, future)
        return approval_id

    async def wait_approval(self, approval_id: str, timeout: float = APPROVAL_TIMEOUT_S) -> str:
        """'allow', 'deny' or 'timeout'."""
        entry = self.approvals.get(approval_id)
        if entry is None:
            return "deny"
        if settings.hosted:
            try:
                said = await link_relay.wait_answer(approval_id, timeout)
            finally:
                self.approvals.pop(approval_id, None)
            if said == "allow_chat" and entry.action != "handover":
                self.allowed.add((entry.conversation_id, entry.device_id, entry.action))
            return "allow" if said == "allow_chat" else said
        try:
            return await asyncio.wait_for(entry.future, timeout)
        except asyncio.TimeoutError:
            return "timeout"
        finally:
            self.approvals.pop(approval_id, None)

    async def give_answer(self, user_id: str, approval_id: str, allow: bool, for_chat: bool = False) -> bool:
        if settings.hosted:
            return await link_relay.answer(user_id, approval_id, allow, for_chat)
        return self.answer(user_id, approval_id, allow, for_chat)

    def answer(self, user_id: str, approval_id: str, allow: bool, for_chat: bool = False) -> bool:
        entry = self.approvals.get(approval_id)
        if entry is None or entry.user_id != user_id or entry.future.done():
            return False
        if allow and for_chat and entry.action != "handover":  # the user's turn is theirs each time
            self.allowed.add((entry.conversation_id, entry.device_id, entry.action))
        entry.future.set_result("allow" if allow else "deny")
        return True


hub = Hub()
