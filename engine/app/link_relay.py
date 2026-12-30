"""Computers and approvals when Lumisk runs online, where every request may land on another engine.

On one engine the hub (devices_hub.py) keeps all of this in memory. Online, the engine that answers the chat, the one
the computer is asking for work and the one that gets the Allow / Deny press are often three different ones, so jobs,
pairing codes and answers go through the database they share. What a job says and what the computer sends back is
encrypted there and deleted as soon as it has been delivered.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from typing import Any

from sqlalchemy import delete, select, update

from .db import SessionLocal
from .models import Device, LinkAnswer, LinkCode, LinkJob, utcnow
from .security import decrypt_secret, encrypt_secret, token_hash

RESULT_LOOK_S = 0.4  # how often the chat looks for the computer's result
JOB_LOOK_S = 1.0  # how often a waiting computer's request looks for a job
ANSWER_LOOK_S = 0.5
KEEP_JOB_S = 600.0
KEEP_ANSWER_S = 86_400.0
GONE = {"ok": False, "output": "This computer was disconnected from Lumisk."}


# ------------------------------------------------------------------ pairing codes
async def save_code(code: str, user_id: str, full_access: bool, ttl: float) -> None:
    now = time.time()
    async with SessionLocal() as session:
        await session.execute(delete(LinkCode).where((LinkCode.expires_at < now) | (LinkCode.user_id == user_id)))
        session.add(LinkCode(code_hash=token_hash(code), user_id=user_id, full_access=full_access, expires_at=now + ttl))
        await session.commit()


async def use_code(code: str) -> tuple[str, bool] | None:
    async with SessionLocal() as session:
        row = (await session.execute(delete(LinkCode).where(LinkCode.code_hash == token_hash(code)).returning(
            LinkCode.user_id, LinkCode.full_access, LinkCode.expires_at))).first()
        await session.commit()
    return (row[0], bool(row[1])) if row and row[2] >= time.time() else None


# ------------------------------------------------------------------ who is online, what was allowed for a chat
async def state_of(user_id: str) -> tuple[list[tuple[Device, float]], set[tuple[str, str, str]]]:
    """(this person's computers with the seconds since each was seen, what they allowed for a whole chat)."""
    async with SessionLocal() as session:
        devices = list((await session.scalars(select(Device).where(Device.user_id == user_id, Device.enabled.is_(True)))).all())
        allowed = (await session.execute(select(LinkAnswer.conversation_id, LinkAnswer.device_id, LinkAnswer.action).where(
            LinkAnswer.user_id == user_id, LinkAnswer.state == "allow_chat", LinkAnswer.created_at > time.time() - KEEP_ANSWER_S))).all()
    now = utcnow()
    return ([(d, (now - d.last_seen).total_seconds() if d.last_seen else 1e9) for d in devices],
            {(c, d, a) for c, d, a in allowed})


async def forget_jobs(device_id: str) -> None:
    async with SessionLocal() as session:
        await session.execute(delete(LinkJob).where(LinkJob.device_id == device_id))
        await session.commit()


# ------------------------------------------------------------------ jobs
async def run(device_id: str, action: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
    job_id = secrets.token_hex(8)
    async with SessionLocal() as session:
        if await session.scalar(select(Device.id).where(Device.id == device_id, Device.enabled.is_(True))) is None:
            return dict(GONE)
        await session.execute(delete(LinkJob).where(LinkJob.created_at < time.time() - KEEP_JOB_S))
        session.add(LinkJob(id=job_id, device_id=device_id, created_at=time.time(), valid_until=time.time() + timeout,
                            job=encrypt_secret(json.dumps({"id": job_id, "action": action, "args": args}))))
        await session.commit()
    end = time.monotonic() + timeout
    try:
        while time.monotonic() < end:
            await asyncio.sleep(RESULT_LOOK_S)
            async with SessionLocal() as session:
                row = (await session.execute(select(LinkJob.result).where(LinkJob.id == job_id))).first()
            if row is None:  # removed or paused meanwhile
                return dict(GONE)
            if row[0] is not None:
                return json.loads(decrypt_secret(row[0]) or json.dumps(GONE))
        return {"ok": False, "output": "The computer didn't answer in time. Is Lumisk Link still running there?"}
    finally:
        await asyncio.shield(_drop(job_id))


async def _drop(job_id: str) -> None:
    async with SessionLocal() as session:
        await session.execute(delete(LinkJob).where(LinkJob.id == job_id))
        await session.commit()


async def next_job(device_id: str, wait: float) -> dict[str, Any] | None:
    end = time.monotonic() + wait
    while True:
        async with SessionLocal() as session:
            job_id = await session.scalar(select(LinkJob.id).where(
                LinkJob.device_id == device_id, LinkJob.taken.is_(False), LinkJob.valid_until > time.time())
                .order_by(LinkJob.created_at).limit(1))
            if job_id is not None:  # only one request gets it, even when two ask at the same moment
                job = (await session.execute(update(LinkJob).where(LinkJob.id == job_id, LinkJob.taken.is_(False))
                                             .values(taken=True).returning(LinkJob.job))).first()
                await session.commit()
                if job is not None and (text := decrypt_secret(job[0])):
                    return json.loads(text)
        left = end - time.monotonic()
        if left <= 0:
            return None
        await asyncio.sleep(min(JOB_LOOK_S, left))


async def finish(device_id: str, job_id: str, result: dict[str, Any]) -> bool:
    async with SessionLocal() as session:
        done = await session.execute(update(LinkJob).where(
            LinkJob.id == job_id, LinkJob.device_id == device_id, LinkJob.taken.is_(True), LinkJob.result.is_(None))
            .values(result=encrypt_secret(json.dumps(result)), job=""))
        await session.commit()
    return bool(done.rowcount)


# ------------------------------------------------------------------ Allow / Deny
async def ask(approval_id: str, user_id: str, conversation_id: str, device_id: str, action: str) -> None:
    async with SessionLocal() as session:
        await session.execute(delete(LinkAnswer).where(LinkAnswer.created_at < time.time() - KEEP_ANSWER_S))
        session.add(LinkAnswer(id=approval_id, user_id=user_id, conversation_id=conversation_id, device_id=device_id,
                               action=action, created_at=time.time()))
        await session.commit()


async def wait_answer(approval_id: str, timeout: float) -> str:
    """'allow', 'allow_chat', 'deny' or 'timeout'."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        async with SessionLocal() as session:
            state = await session.scalar(select(LinkAnswer.state).where(LinkAnswer.id == approval_id))
        if state is None:
            return "deny"
        if state != "waiting":
            return state
        await asyncio.sleep(ANSWER_LOOK_S)
    async with SessionLocal() as session:  # too late now: a press after this must not count
        await session.execute(delete(LinkAnswer).where(LinkAnswer.id == approval_id, LinkAnswer.state == "waiting"))
        await session.commit()
    return "timeout"


async def answer(user_id: str, approval_id: str, allow: bool, for_chat: bool) -> bool:
    async with SessionLocal() as session:
        done = await session.execute(update(LinkAnswer).where(
            LinkAnswer.id == approval_id, LinkAnswer.user_id == user_id, LinkAnswer.state == "waiting")
            .values(state=("allow_chat" if for_chat else "allow") if allow else "deny"))
        await session.commit()
    return bool(done.rowcount)
