"""FastAPI dependencies: current user, client IP, admin guard."""
from __future__ import annotations

import hmac

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .db import get_session
from .errors import ApiError
from .models import Device, SessionRow, User, utcnow
from .observability import security_event
from .security import token_hash

SESSION_COOKIE = "ai_session"
SESSION_DAYS = 30


def client_ip(request: Request) -> str:
    """Trust X-Forwarded-For only when the request carries the shared secret of our
    own Next.js proxy, so nobody can spoof their IP to dodge rate limits."""
    secret = settings.internal_proxy_secret
    if secret and hmac.compare_digest(request.headers.get("x-internal-secret", ""), secret):
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


async def load_user(request: Request, session: AsyncSession) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = await session.get(SessionRow, token_hash(token))
    user = await session.get(User, row.user_id) if row is not None and row.expires_at >= utcnow() else None
    # Hands the database connection back until the route needs it. A request that then waits for a model, a computer or
    # a download would otherwise keep it all that time, and a few dozen people would use up every connection.
    await session.commit()
    return user


async def require_device(request: Request, session: AsyncSession = Depends(get_session)) -> Device:
    """A paired computer (Lumisk Link or the Lumisk app), by its own token."""
    token = request.headers.get("x-device-token", "")
    if len(token) < 20:
        raise ApiError(401, "device_unauthorized", "This computer isn't paired. Run: node companion/lumisk-link.mjs pair CODE")
    device = (await session.execute(select(Device).where(Device.token_hash == token_hash(token)))).scalar_one_or_none()
    if device is None:
        raise ApiError(401, "device_unauthorized", "This computer was removed from Lumisk. Pair it again.")
    if not device.enabled:
        raise ApiError(403, "device_paused", "This computer is paused in Lumisk (Settings, Your computers).")
    return device


async def user_or_device(request: Request, session: AsyncSession = Depends(get_session)) -> User | None:
    """The signed-in user, or the owner of the paired computer that is asking (the Lumisk app talks to the engine
    with its device token). Only for what the app needs: chatting, transcription and Allow / Deny answers. A device
    token never opens the account itself (settings, billing, history, deletion)."""
    user = await load_user(request, session)
    if user is None and request.headers.get("x-device-token"):
        device = await require_device(request, session)
        user = await session.get(User, device.user_id)
        request.state.by_device = True
    return user


async def require_app_user(user: User | None = Depends(user_or_device)) -> User:
    if user is None:
        raise ApiError(401, "no_session", "Start a guest session or sign in first.")
    return user


async def optional_user(request: Request, session: AsyncSession = Depends(get_session)) -> User | None:
    return await load_user(request, session)


async def require_user(request: Request, session: AsyncSession = Depends(get_session)) -> User:
    user = await load_user(request, session)
    if user is None:
        raise ApiError(401, "no_session", "Start a guest session or sign in first.")
    return user


async def require_member(user: User = Depends(require_user)) -> User:
    if user.is_guest:
        raise ApiError(403, "signup_required", "Create a free account to use this.")
    return user


async def require_admin(request: Request, user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        security_event("admin_refused", user=user.id, path=request.url.path)
        raise ApiError(403, "forbidden", "Admins only.")
    if request.method not in ("GET", "HEAD"):
        security_event("admin_change", admin=user.id, method=request.method, path=request.url.path)
    return user
