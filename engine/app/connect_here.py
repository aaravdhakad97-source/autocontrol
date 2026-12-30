"""Connect the computer Lumisk runs on, once the person sitting at it presses Allow.

Lumisk Link is started (see local_link.py) and first shows a small Allow / Deny window on this computer's screen,
naming the account that asked. Only someone at the computer can answer it, so a stranger on the same Wi-Fi who
signs up can't take it over. Allow pairs it with full access; Deny (or no answer in 2 minutes) changes nothing.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import local_link
from .config import settings
from .devices_hub import hub
from .models import Device

ASK_TIMEOUT_S = 120  # how long the window on the screen waits for an answer
QUIET_AFTER_DENY_S = 30 * 60  # "ask when Lumisk opens" stays quiet this long after a Deny
DEFAULT_SERVER = "http://localhost:3000"

_pending: dict[str, tuple[str, float]] = {}  # user id -> (code, when the window opened)
_codes: dict[str, str] = {}  # code -> user id
_declined: dict[str, float] = {}  # user id -> when they pressed Deny
_resumed: dict[str, float] = {}  # user id -> when Lumisk Link was restarted for them without asking
_finishing: dict[str, float] = {}  # user id -> when they pressed Allow; Link is saving its key and starting
FINISH_WAIT_S = 130  # a busy computer can take this long
RESUME_WAIT_S = 25  # a restarted Link that isn't online by then is asked for again (Allow / Deny)


def problem(user: Any) -> str | None:
    """Why this computer can't be connected from here, or None."""
    if user.is_guest:
        return "Doing things on your computer needs a free account."
    if (getattr(user, "email", None) or "").lower().endswith("@demo.test"):
        return "Demo accounts can't connect a real computer: their password is public. Use your own account."
    if not settings.private_here:
        return "Connecting in one step works when Lumisk runs on your own computer."
    if not local_link.LINK_SCRIPT.exists():
        return "Lumisk Link is missing from this copy of Lumisk (companion/lumisk-link.mjs)."
    if local_link.node_path() is None:
        return "Lumisk Link needs Node.js 18 or newer on this computer."
    return None


def computer_name() -> str:
    return (os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "This computer")[:60]


def asking(user_id: str) -> bool:
    entry = _pending.get(user_id)
    return entry is not None and time.monotonic() - entry[1] < ASK_TIMEOUT_S + 15


def recently_declined(user_id: str) -> bool:
    when = _declined.get(user_id)
    return when is not None and time.monotonic() - when < QUIET_AFTER_DENY_S


def label_for(user: Any) -> str:
    return (getattr(user, "email", None) or getattr(user, "name", None) or "your Lumisk account")[:120]


def begin(user: Any, server: str = DEFAULT_SERVER) -> None:
    begin_for(user.id, label_for(user), server)


def begin_for(user_id: str, label: str, server: str = DEFAULT_SERVER) -> None:
    """Open the Allow / Deny window on this computer (unless one is already open for this account)."""
    if asking(user_id) or finishing(user_id):
        return
    code = hub.new_code(user_id, full_access=True)
    local_link.start_link(code, server, computer_name(), asked_by=label)
    for old, uid in list(_codes.items()):
        if uid == user_id:
            _codes.pop(old, None)
    _pending[user_id] = (code, time.monotonic())
    _codes[code] = user_id


# ------------------------------------------------------------------ already allowed: start Link again, no question
def saved_link() -> bool:
    """This computer has Lumisk Link's saved settings with a key (it was allowed before)."""
    folder = Path(os.environ.get("LUMISK_LINK_DIR") or Path.home() / ".lumisk-link")
    try:
        return bool(json.loads((folder / "config.json").read_text(encoding="utf-8")).get("token"))
    except (OSError, ValueError, AttributeError):
        return False


async def allowed_before(session: AsyncSession, user_id: str) -> bool:
    """This account already has this computer (by name), not paused, and its Link settings are here."""
    if not saved_link():
        return False
    row = await session.execute(select(Device.id).where(
        Device.user_id == user_id, Device.name == computer_name(), Device.enabled.is_(True)).limit(1))
    return row.first() is not None


def try_resume(user_id: str) -> bool:
    """Restart the already-allowed Link. False when that was just tried and it didn't come online: ask instead."""
    when = _resumed.get(user_id)
    now = time.monotonic()
    if when is not None and now - when < RESUME_WAIT_S:
        return True  # starting
    if when is not None and now - when < 600:
        return False
    local_link.resume_link()
    _resumed[user_id] = now
    return True


def resuming(user_id: str) -> bool:
    when = _resumed.get(user_id)
    return when is not None and time.monotonic() - when < RESUME_WAIT_S


def allowed(user_id: str) -> None:
    """Allow was pressed and the computer paired: no second window while Link gets going."""
    paired(user_id)
    _finishing[user_id] = time.monotonic()


def finishing(user_id: str) -> bool:
    if hub.online(user_id):
        _finishing.pop(user_id, None)
    when = _finishing.get(user_id)
    return when is not None and time.monotonic() - when < FINISH_WAIT_S


def _key(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def decline(code: str) -> bool:
    """The person at the computer pressed Deny (or didn't answer)."""
    user_id = _codes.pop(_key(code), None)
    if user_id is None:
        return False
    _pending.pop(user_id, None)
    _declined[user_id] = time.monotonic()
    hub.codes.pop(_key(code), None)
    return True


def paired(user_id: str) -> None:
    _resumed.pop(user_id, None)
    entry = _pending.pop(user_id, None)
    if entry:
        _codes.pop(entry[0], None)
    _declined.pop(user_id, None)


async def wait(user_id: str, timeout: float = ASK_TIMEOUT_S + 10) -> str:
    """'connected', 'declined' or 'timeout'."""
    end = time.monotonic() + max(1.0, timeout)
    while time.monotonic() < end:
        if hub.online(user_id):
            paired(user_id)
            _finishing.pop(user_id, None)
            return "connected"
        if user_id not in _pending and not resuming(user_id) and not finishing(user_id):
            return "declined" if recently_declined(user_id) else "timeout"
        await asyncio.sleep(0.4)
    return "timeout"
