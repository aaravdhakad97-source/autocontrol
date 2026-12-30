"""Tasks Lumisk does by itself: "every morning at 8, summarise my unread email".

Each run is an ordinary message in a chat of its own, sent as the member: the same limits, credits, moderation and
Allow / Deny as when they type it. A run that was due while the engine was off still happens if it's less than twelve
hours late; older ones are skipped, never piled up.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, func, select
from starlette.requests import Request

from .config import settings
from .db import SessionLocal
from .errors import ApiError
from .models import Conversation, Routine, SessionRow, User, utcnow
from .security import new_token, token_hash

log = logging.getLogger("engine.routines")

EVERY = ("once", "hour", "day", "weekday", "week")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MAX_PER_USER = 20
LATE = timedelta(hours=12)
TICK_S = 20.0
MAX_AT_ONCE = 2

_ASKS = re.compile(
    r"\b(?:every|each) (?:\w+ )?(?:hour|day|morning|afternoon|evening|night|weekday|week|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|\b(?:daily|hourly|weekly)\b[^.?!\n]{0,30}\bat \d|\bon a schedule\b|\bschedule (?:this|a task|it to run)\b", re.I)
# "tomorrow at 9 open youtube", "tonight at 8 make a video about the match": once, at a time, said first.
_ONCE = re.compile(
    r"^\s*(?:(?:hey |ok |okay )?lumisk[,.]? )?(?:please )?(?:tomorrow|tonight|today|this (?:evening|afternoon)|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"|at \d{1,2}(?:[:.]\d\d)? ?(?:am|pm|a\.m\.|p\.m\.|o'clock)?(?: (?:today|tomorrow|tonight))?|in (?:\d+|an?|one|two|three|half an) (?:minutes?|hours?))\b"
    r"(?:,? at \d{1,2}(?:[:.]\d\d)? ?(?:am|pm)?)?,? (?:please )?(?:send|check|read|summari[sz]e|post|upload|make|create|write|search|look|find|tell|give|open|run|do|update|research|report|clean|back ?up)\b", re.I)
_DOES = re.compile(r"\b(?:send|check|read|summari[sz]e|post|upload|make|create|write|search|look|find|tell|give|remind|open|run|do|update|research|report|clean|back ?up)\b", re.I)
_WONDERS = re.compile(r"^\s*(?:why|how (?:do|does|can|often|many|much)|what (?:is|are|happens)|should|is|are|does)\b", re.I)


def asks_for_one(text: str) -> bool:
    """A request to do something again and again by itself (not a question about habits, or text to write)."""
    if len(text) > 1_500 or _WONDERS.search(text) or not _DOES.search(text):
        return False
    if re.search(r"\b(?:essay|story|poem|article|blog|website|app|plan for|routine for|timetable|script)\b", text, re.I):
        return False
    return bool(_ASKS.search(text) or _ONCE.search(text))


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")


def parse(raw: dict[str, Any], tz: str | None) -> dict[str, Any]:
    """{"every", "at", "day", "date", "tz"} from a form or a model. ValueError says what is wrong."""
    every = str(raw.get("every") or "day").strip().lower().rstrip("s")
    day = str(raw.get("day") if raw.get("day") is not None else "").strip().lower()
    if every in DAYS:
        every, day = "week", every
    every = {"daily": "day", "hourly": "hour", "weekly": "week", "morning": "day", "evening": "day", "night": "day"}.get(every, every)
    if every not in EVERY:
        raise ValueError(f"every must be one of: {', '.join(EVERY)}.")
    clock = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", str(raw.get("at") or "09:00").strip().lower())
    if not clock:
        raise ValueError('at must be a time like "09:00".')
    hour, minute = int(clock.group(1)), int(clock.group(2) or 0)
    if clock.group(3):
        hour = hour % 12 + (12 if clock.group(3) == "pm" else 0)
    if hour > 23 or minute > 59:
        raise ValueError('at must be a time like "09:00".')
    number = int(day) if day.isdigit() and int(day) < 7 else next((i for i, d in enumerate(DAYS) if day and d.startswith(day[:3])), 0)
    date = str(raw.get("date") or "").strip()
    if every == "once":
        date = date or datetime.now(zone(tz)).date().isoformat()
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise ValueError('date must look like "2027-01-31".') from None
    out = {"every": every, "at": f"{hour:02d}:{minute:02d}", "day": number, "date": date if every == "once" else "", "tz": zone(tz).key}
    if every == "once" and next_run(out, utcnow()) is None:
        raise ValueError("That time has already passed.")
    return out


def next_run(when: dict[str, Any], after: datetime) -> datetime | None:
    """The first time after `after` (both naive UTC, like the database). None when a one-time task is over."""
    tz = zone(when["tz"])
    hour, minute = (int(x) for x in when["at"].split(":"))
    now = after.replace(tzinfo=timezone.utc).astimezone(tz)

    def utc(local: datetime) -> datetime:
        return local.astimezone(timezone.utc).replace(tzinfo=None)

    if when["every"] == "once":
        at = utc(datetime.strptime(when["date"], "%Y-%m-%d").replace(hour=hour, minute=minute, tzinfo=tz))
        return at if at > after else None
    if when["every"] == "hour":
        at = now.replace(minute=minute, second=0, microsecond=0)
        return utc(at if at > now else at + timedelta(hours=1))
    for ahead in range(0, 9):
        date = (now + timedelta(days=ahead)).date()
        if when["every"] == "weekday" and date.weekday() > 4 or when["every"] == "week" and date.weekday() != when["day"]:
            continue
        at = utc(datetime(date.year, date.month, date.day, hour, minute, tzinfo=tz))
        if at > after:
            return at
    return None


def in_words(when: dict[str, Any]) -> str:
    at = when["at"]
    return {"once": f"once, on {when['date']} at {at}", "hour": f"every hour at {at[3:]} minutes past", "day": f"every day at {at}",
            "weekday": f"every weekday at {at}", "week": f"every {DAYS[when['day']].title()} at {at}"}[when["every"]]


def when_of(row: Routine) -> dict[str, Any]:
    return {"every": row.every, "at": row.at, "day": row.day, "date": row.date, "tz": row.tz}


async def create(user_id: str, name: str, prompt: str, when: dict[str, Any]) -> Routine:
    async with SessionLocal() as session:
        have = await session.scalar(select(func.count()).select_from(Routine).where(Routine.user_id == user_id)) or 0
        if have >= MAX_PER_USER:
            raise ValueError(f"You can have up to {MAX_PER_USER} scheduled tasks.")
        row = Routine(user_id=user_id, name=" ".join(name.split())[:80] or "Task", prompt=prompt.strip(),
                      next_run=next_run(when, utcnow()), **when)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


# ------------------------------------------------------------------ running them
def _request(token: str) -> Request:
    return Request({"type": "http", "http_version": "1.1", "method": "POST", "path": "/chat", "raw_path": b"/chat", "query_string": b"",
                    "scheme": "http", "server": ("localhost", 80), "client": ("scheduled", 0), "state": {"scheduled": True},
                    "headers": [(b"cookie", f"{_cookie()}={token}".encode()), (b"user-agent", b"scheduled task")]})


def _cookie() -> str:
    from .deps import SESSION_COOKIE
    return SESSION_COOKIE


async def _run(routine_id: str) -> None:
    """Send the task as a message of its owner and wait for the end."""
    from .routes.chat import ChatIn, chat

    async with SessionLocal() as session:
        row = await session.get(Routine, routine_id)
        user = await session.get(User, row.user_id) if row else None
        if row is None or user is None or user.is_guest or user.abuse_flag:
            return
        token = new_token()
        session.add(SessionRow(id=token_hash(token), user_id=user.id, expires_at=utcnow() + timedelta(hours=1), ip="scheduled",
                               user_agent="scheduled task"))
        await session.commit()
        prompt, tz, name = row.prompt, row.tz, row.name
    status, conversation = "Didn't finish.", ""
    try:
        async with SessionLocal() as session:
            answer = await chat(ChatIn(message=prompt, mode="agent", tz=tz), _request(token), session)
        async for chunk in answer.body_iterator:
            text = chunk if isinstance(chunk, str) else chunk.decode()
            event = re.match(r"event: (\w+)\s+data: (.*)", text, re.S)
            if not event or event.group(1) not in ("meta", "done", "error"):
                continue
            data = json.loads(event.group(2))
            conversation = str(data.get("conversation_id") or conversation)
            if event.group(1) == "done":
                status = "Done."
            elif event.group(1) == "error":
                status = str(data.get("message") or "Something went wrong.")[:200]
    except ApiError as exc:
        status = exc.message[:200]
    except Exception:  # noqa: BLE001 - one failing task must not stop the others
        log.exception("Scheduled task %s failed", routine_id)
        status = "Something went wrong."
    async with SessionLocal() as session:
        await session.execute(delete(SessionRow).where(SessionRow.id == token_hash(token)))
        row = await session.get(Routine, routine_id)
        if row is not None:
            row.last_status = status
            row.conversation_id = conversation or row.conversation_id
        chat_row = await session.get(Conversation, conversation) if conversation else None
        if chat_row is not None:
            chat_row.title = name[:80]
        await session.commit()


async def due(now: datetime) -> list[str]:
    """The tasks to run now. Each one's next time is set before it runs, so a crash never repeats it."""
    ids: list[str] = []
    async with SessionLocal() as session:
        rows = (await session.execute(select(Routine).where(Routine.enabled.is_(True), Routine.next_run.is_not(None),
                                                            Routine.next_run <= now).order_by(Routine.next_run))).scalars().all()
        for row in rows:
            late = now - row.next_run
            row.next_run = next_run(when_of(row), now)
            if row.next_run is None:
                row.enabled = False
            if late <= LATE:
                row.last_run, row.last_status = now, "Working on it…"
                ids.append(row.id)
            else:
                row.last_status = "Skipped: Lumisk wasn't running at that time."
        await session.commit()
    return ids


_running: set[asyncio.Task[Any]] = set()


def run_now(routine_id: str) -> None:
    task = asyncio.create_task(_limited(routine_id))
    _running.add(task)
    task.add_done_callback(_running.discard)


_slots = asyncio.Semaphore(MAX_AT_ONCE)


async def _limited(routine_id: str) -> None:
    async with _slots:
        await _run(routine_id)


async def loop() -> None:
    if not settings.routines:
        return
    while True:
        try:
            for routine_id in await due(utcnow()):
                run_now(routine_id)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("Looking for scheduled tasks failed")
        await asyncio.sleep(TICK_S)
