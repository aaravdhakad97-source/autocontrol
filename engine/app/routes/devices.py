"""Devices: computers paired with Lumisk Link, the jobs they pick up, and the user's Allow / Deny answers.

Pairing: the signed-in user asks for a one-time code (10 minutes), then runs
`node companion/lumisk-link.mjs pair CODE` on that computer. The device gets a random token (shown to it
once; we keep only its SHA-256) and from then on sends it in the X-Device-Token header.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..deps import client_ip, require_app_user, require_device, require_member, require_user
from ..devices_hub import ONLINE_S, PAIR_TTL_S, hub
from ..errors import ApiError
from .. import connect_here
from ..local_link import LINK_SCRIPT
from ..models import Device, User, utcnow
from ..observability import security_event
from ..ratelimit import limiter
from . import voice

router = APIRouter(prefix="/devices", tags=["devices"])

MAX_DEVICES = 5
POLL_WAIT_S = 25.0
MAX_OUTPUT = 60_000
MAX_IMAGE_B64 = 4_000_000
PLATFORMS = {"windows", "macos", "linux", "android", "ios"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _clean_report(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    folders = [str(f)[:400] for f in (raw.get("folders") or []) if isinstance(f, str)][:20]
    abilities = raw.get("abilities") or {}
    return {
        "folders": folders,
        "abilities": {k: bool(abilities.get(k)) for k in ("files", "terminal", "control")},
        "hands": bool(raw.get("hands")),  # it can read any window and press things by name (LumiskHands.exe)
        "projects": str(raw.get("projects") or "")[:300],  # where new projects go on it
        "confirm_on_device": bool(raw.get("confirm_on_device")),
        "full_access": bool(raw.get("full_access")),  # this computer lets Lumisk use any folder (except system ones)
        "version": str(raw.get("version") or "")[:20],
    }


def _public(device: Device) -> dict[str, Any]:
    report = device.report or {}
    return {
        "id": device.id,
        "name": device.name,
        "platform": device.platform,
        "online": device.enabled and hub.is_online(device.id),
        "enabled": device.enabled,
        "full_access": device.full_access,
        "folders": report.get("folders", []),
        "abilities": report.get("abilities", {}),
        "confirm_on_device": report.get("confirm_on_device", False),
        "last_seen": device.last_seen.isoformat() + "Z" if device.last_seen else None,
        "created_at": device.created_at.isoformat() + "Z",
    }


async def _owned(session: AsyncSession, user: User, device_id: str) -> Device:
    device = await session.get(Device, device_id)
    if device is None or device.user_id != user.id:
        raise ApiError(404, "not_found", "Device not found.")
    return device


# ------------------------------------------------------------------ the owner, in the app
@router.get("")
async def list_devices(request: Request, user: User = Depends(require_user),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await hub.sync(user.id)
    rows = (await session.execute(select(Device).where(Device.user_id == user.id).order_by(Device.created_at))).scalars()
    problem = connect_here.problem(user)
    return {"devices": [_public(d) for d in rows], "online_window_s": ONLINE_S,
            "can_connect_here": problem is None, "connect_here_problem": problem,
            "asking": connect_here.asking(user.id)}


# ------------------------------------------------------------------ one permission: the computer Lumisk runs on
_LOCAL_SERVER = re.compile(r"^http://(localhost|127\.0\.0\.1|\[::1\]):\d{2,5}$")


class ConnectHereIn(BaseModel):
    server: str | None = Field(default=None, max_length=40)  # this page's own address, when it's a local one
    auto: bool = False  # asked because Lumisk was opened, not because the person pressed a button


@router.post("/connect-here")
async def connect_here_route(body: ConnectHereIn, user: User = Depends(require_member),
                             session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Open the Allow / Deny window on this computer's screen. Allow there connects it with full access."""
    problem = connect_here.problem(user)
    if problem:
        raise ApiError(403, "connect_here_unavailable", problem)
    finishing = connect_here.finishing(user.id)  # asked first: it also forgets an Allow that has come online
    if hub.online(user.id):
        return {"ok": True, "status": "connected"}
    if finishing or connect_here.resuming(user.id):
        return {"ok": True, "status": "starting"}
    try:
        if await connect_here.allowed_before(session, user.id) and connect_here.try_resume(user.id):
            return {"ok": True, "status": "starting"}  # allowed before: Link just wasn't running
    except OSError:
        pass
    if body.auto and connect_here.recently_declined(user.id):
        return {"ok": True, "status": "quiet"}  # they pressed Deny not long ago: don't ask on every page load
    if connect_here.asking(user.id):
        return {"ok": True, "status": "asking"}
    ok, _ = await limiter.hit(f"connect-here:{user.id}", 8, 600)
    if not ok:
        raise ApiError(429, "rate_limited", "Too many tries. Wait a few minutes.")
    server = body.server if body.server and _LOCAL_SERVER.match(body.server) else connect_here.DEFAULT_SERVER
    try:
        connect_here.begin(user, server)
    except OSError as exc:
        raise ApiError(500, "link_failed", f"Couldn't start Lumisk Link: {exc.strerror or exc}") from None
    return {"ok": True, "status": "asking", "expires_in": connect_here.ASK_TIMEOUT_S}


class DeclinedIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


@router.post("/link/declined")
async def link_declined(body: DeclinedIn, request: Request) -> dict[str, bool]:
    """Lumisk Link: the person at the computer pressed Deny (the one-time code is the proof)."""
    ok, _ = await limiter.hit(f"declined:{client_ip(request)}", 20, 600)
    if not ok:
        raise ApiError(429, "rate_limited", "Too many requests.")
    return {"ok": connect_here.decline(body.code)}


@router.post("/pair-code")
async def pair_code(user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    count = (await session.execute(select(func.count()).select_from(Device).where(Device.user_id == user.id))).scalar_one()
    if count >= MAX_DEVICES:
        raise ApiError(400, "too_many_devices", f"You can pair up to {MAX_DEVICES} computers. Remove one first.")
    ok, _ = await limiter.hit(f"pair-code:{user.id}", 10, 3_600)
    if not ok:
        raise ApiError(429, "rate_limited", "Too many pairing codes this hour. Try again later.")
    code = await hub.make_code(user.id)
    return {"code": f"{code[:4]}-{code[4:]}", "expires_in": PAIR_TTL_S}


class PatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    enabled: bool | None = None
    full_access: bool | None = None  # False: ask before each risky action again


@router.patch("/{device_id}")
async def update_device(device_id: str, body: PatchIn, user: User = Depends(require_user),
                        session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    device = await _owned(session, user, device_id)
    if body.name is not None:
        device.name = body.name.strip()
    if body.enabled is not None:
        device.enabled = body.enabled
        if not body.enabled:
            await hub.forget_everywhere(device.id)
    if body.full_access is not None:
        device.full_access = body.full_access
        security_event("computer_access_changed", user=user.id, computer=device.id, full_access=body.full_access)
        live = hub.devices.get(device.id)
        if live is not None:
            live.full_access = body.full_access
    await session.commit()
    return {"device": _public(device)}


@router.delete("/{device_id}")
async def remove_device(device_id: str, user: User = Depends(require_user),
                        session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    device = await _owned(session, user, device_id)
    await session.delete(device)
    await session.commit()
    hub.forget(device_id)
    security_event("computer_removed", user=user.id, computer=device_id)
    return {"ok": True}


class AnswerIn(BaseModel):
    allow: bool
    for_chat: bool = False


@router.post("/approvals/{approval_id}")
async def answer_approval(approval_id: str, body: AnswerIn, user: User = Depends(require_app_user)) -> dict[str, Any]:
    if not await hub.give_answer(user.id, approval_id, body.allow, body.for_chat):
        raise ApiError(404, "approval_gone", "This request was already answered or has expired.")
    return {"ok": True}


# ------------------------------------------------------------------ the computer (Lumisk Link)


@router.get("/link/script")
async def link_script() -> Response:
    """Lumisk Link itself, for the one-click setup file (it has no secrets: pairing needs a one-time code)."""
    try:
        body = LINK_SCRIPT.read_bytes()
    except OSError:
        raise ApiError(404, "not_found", "Lumisk Link isn't available on this server.") from None
    return Response(body, media_type="text/javascript; charset=utf-8", headers={"cache-control": "no-store"})


class PairIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    name: str = Field(min_length=1, max_length=60)
    platform: str = Field(default="windows", max_length=20)
    report: dict[str, Any] | None = None


@router.post("/pair")
async def pair(body: PairIn, request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    ok, _ = await limiter.hit(f"pair:{client_ip(request)}", 10, 600)
    if not ok:
        raise ApiError(429, "rate_limited", "Too many pairing attempts. Wait a few minutes.")
    used = await hub.redeem_code(body.code)
    if used is None:
        raise ApiError(400, "bad_code", "That pairing code is wrong or has expired. Get a new one in Settings, Your computers.")
    token = secrets.token_urlsafe(32)
    platform = body.platform.lower() if body.platform.lower() in PLATFORMS else "windows"
    user_id, full_access = used
    if full_access:
        # Connected from Lumisk itself: this computer replaces its own old entry (the new Link stops the old copy).
        same = select(Device).where(Device.user_id == user_id, Device.name == body.name.strip())
        for old in (await session.execute(same)).scalars():
            hub.forget(old.id)
            await session.delete(old)
        connect_here.allowed(user_id)
    device = Device(user_id=user_id, name=body.name.strip(), platform=platform, token_hash=_hash(token),
                    report=_clean_report(body.report), full_access=full_access, last_seen=utcnow())
    session.add(device)
    await session.commit()
    security_event("computer_connected", user=user_id, computer=device.id, full_access=full_access)
    return {"device_id": device.id, "name": device.name, "token": token}


class HelloIn(BaseModel):
    report: dict[str, Any] | None = None


@router.post("/link/hello")
async def hello(body: HelloIn, device: Device = Depends(require_device),
                session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    device.report = _clean_report(body.report)
    device.last_seen = utcnow()
    await session.commit()
    hub.seen(device.id, device.user_id, device.name, device.platform, device.report, device.full_access)
    return {"ok": True, "name": device.name}


@router.get("/link/me")
async def link_me(device: Device = Depends(require_device), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The Lumisk app: what to call the owner, and whether speech can be transcribed on the server."""
    user = await session.get(User, device.user_id)
    name = ((user.name if user else "") or "").strip().split(" ")[0][:40]
    return {"device": device.name, "name": name, "full_access": device.full_access, "stt": voice.can_transcribe()}


@router.get("/link/poll")
async def poll(wait: float = Query(default=POLL_WAIT_S, ge=0, le=POLL_WAIT_S), device: Device = Depends(require_device),
               session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    hub.seen(device.id, device.user_id, device.name, device.platform, device.report or {}, device.full_access)
    # Online, the other engines only know from the database that this computer is there.
    fresh = timedelta(seconds=5) if settings.hosted else timedelta(minutes=2)
    if device.last_seen is None or utcnow() - device.last_seen > fresh:
        device.last_seen = utcnow()
    await session.commit()  # hands the database connection back: hundreds of computers wait here all day
    job = await hub.next_job(device.id, wait)
    hub.touch(device.id)
    return {"job": job}


class ResultIn(BaseModel):
    job_id: str = Field(max_length=32)
    ok: bool = True
    output: str = ""
    needs_ok: str | None = Field(default=None, max_length=600)  # not done yet: the owner has to say yes to this first
    results: list[dict[str, Any]] | None = None  # what a search in the browser found
    page: str | None = None
    image: dict[str, Any] | None = None  # {"mime": "image/jpeg", "data": base64, "width", "height"}


@router.post("/link/result")
async def result(body: ResultIn, device: Device = Depends(require_device),
                 session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    image = None
    if body.image and isinstance(body.image.get("data"), str) and len(body.image["data"]) <= MAX_IMAGE_B64:
        mime = str(body.image.get("mime") or "image/jpeg")
        if mime in ("image/jpeg", "image/png"):
            image = {"mime": mime, "data": body.image["data"], "width": int(body.image.get("width") or 0),
                     "height": int(body.image.get("height") or 0)}
    found = [{"title": str(r.get("title") or "")[:200], "url": str(r.get("url") or "")[:2_000]}
             for r in (body.results or [])[:20] if str(r.get("url") or "").startswith(("http://", "https://"))]
    await session.commit()
    delivered = await hub.deliver(device.id, body.job_id, {
        "ok": body.ok, "output": body.output[:MAX_OUTPUT], "image": image, "needs_ok": body.needs_ok or "",
        "results": found, "page": (body.page or "")[:MAX_OUTPUT]})
    return {"ok": delivered}
