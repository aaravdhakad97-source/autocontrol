"""Scheduled tasks: list, add, change, run now, delete."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import routines
from ..config import settings
from ..db import get_session
from ..deps import require_member
from ..errors import ApiError
from ..models import Routine, User, utcnow
from ..ratelimit import enforce
from .projects import _check_policy

router = APIRouter(prefix="/routines", tags=["routines"])


class RoutineIn(BaseModel):
    name: str = Field(default="", max_length=80)
    prompt: str = Field(min_length=3, max_length=4_000)
    every: str = Field(default="day", max_length=12)
    at: str = Field(default="09:00", max_length=8)
    day: int = Field(default=0, ge=0, le=6)
    date: str = Field(default="", max_length=10)
    tz: str = Field(default="UTC", max_length=64)


class RoutinePatch(BaseModel):
    enabled: bool


def _can_run() -> None:
    if settings.hosted:
        raise ApiError(409, "not_online", "Scheduled tasks don't run in the online version yet. Add them in Lumisk on your computer.")


def _public(r: Routine) -> dict[str, Any]:
    def iso(value: Any) -> str | None:
        return value.isoformat() + "Z" if value else None
    return {"id": r.id, "name": r.name, "prompt": r.prompt, "when": routines.in_words(routines.when_of(r)), "every": r.every, "at": r.at,
            "day": r.day, "date": r.date, "tz": r.tz, "enabled": r.enabled, "next_run": iso(r.next_run) if r.enabled else None,
            "last_run": iso(r.last_run), "last_status": r.last_status, "conversation_id": r.conversation_id or None}


async def _own(session: AsyncSession, routine_id: str, user: User) -> Routine:
    row = await session.get(Routine, routine_id)
    if row is None or row.user_id != user.id:
        raise ApiError(404, "not_found", "Scheduled task not found.")
    return row


def _when(body: RoutineIn) -> dict[str, Any]:
    try:
        return routines.parse(body.model_dump(), body.tz)
    except ValueError as exc:
        raise ApiError(400, "invalid_time", str(exc)) from None


@router.get("")
async def list_all(user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.execute(select(Routine).where(Routine.user_id == user.id).order_by(Routine.created_at.desc()))).scalars()
    return {"routines": [_public(r) for r in rows]}


@router.post("")
async def add(body: RoutineIn, user: User = Depends(require_member)) -> dict[str, Any]:
    _can_run()
    when = _when(body)
    await _check_policy(body.prompt)
    try:
        return {"routine": _public(await routines.create(user.id, body.name or body.prompt, body.prompt, when))}
    except ValueError as exc:
        raise ApiError(400, "too_many", str(exc)) from None


@router.put("/{routine_id}")
async def change(routine_id: str, body: RoutineIn, user: User = Depends(require_member),
                 session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    row = await _own(session, routine_id, user)
    when = _when(body)
    await _check_policy(body.prompt)
    row.name, row.prompt = (" ".join((body.name or body.prompt).split()))[:80], body.prompt.strip()
    for key, value in when.items():
        setattr(row, key, value)
    row.next_run, row.enabled = routines.next_run(when, utcnow()), True
    await session.commit()
    return {"routine": _public(row)}


@router.patch("/{routine_id}")
async def switch(routine_id: str, body: RoutinePatch, user: User = Depends(require_member),
                 session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if body.enabled:
        _can_run()
    row = await _own(session, routine_id, user)
    row.next_run = routines.next_run(routines.when_of(row), utcnow())
    if body.enabled and row.next_run is None:
        raise ApiError(400, "invalid_time", "That time has already passed. Edit the task to pick a new one.")
    row.enabled = body.enabled
    await session.commit()
    return {"routine": _public(row)}


@router.post("/{routine_id}/run")
async def run(routine_id: str, user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    _can_run()
    row = await _own(session, routine_id, user)
    await enforce(f"routine-run:{user.id}", 10, 3_600, "That's a lot of runs this hour. Try again later.")
    row.last_run, row.last_status = utcnow(), "Working on it…"
    await session.commit()
    routines.run_now(row.id)
    return {"routine": _public(row)}


@router.delete("/{routine_id}")
async def remove(routine_id: str, user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await session.delete(await _own(session, routine_id, user))
    await session.commit()
    return {"ok": True}
