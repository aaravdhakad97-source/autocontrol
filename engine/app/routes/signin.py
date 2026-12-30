"""Passwordless sign-in: Google (OAuth 2.0 / OpenID Connect) and a one-time email link.

Google needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (read live from .env) and this redirect URI
in the Google Cloud console: {PUBLIC_URL}/api/engine/auth/google/callback. The email link works
with the configured mail service; without one, the link is shown in the browser, but
only when Lumisk answers this computer alone.

Either way the address is proven, so a new account is created already confirmed (signup credits
included) and an existing one simply signs in. A guest's chats come along.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from dotenv import dotenv_values
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import captcha, credits, mailer, observability, verification
from ..config import ENV_FILE, settings
from ..db import get_session
from ..deps import client_ip, load_user
from ..devices_hub import hub
from ..errors import ApiError
from ..models import (
    ApiKey, AppConnection, AppSignIn, Conversation, Device, MediaFile, RepoLink, Routine, SessionRow, Skill, User,
)
from ..ratelimit import enforce
from .common import DISPOSABLE_DOMAINS, EMAIL_RE, new_referral_code, open_session, set_session_cookie, user_payload

router = APIRouter(prefix="/auth", tags=["auth"])

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
STATE_COOKIE = "oauth_state"
STATE_TTL_S = 600
LINK_TTL_S = 900


def live_env(name: str) -> str:
    """Read at use time, so a key added to .env works without a restart."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    try:
        return str(dotenv_values(ENV_FILE).get(name) or "").strip()
    except OSError:
        return ""


def google_configured() -> bool:
    return bool(live_env("GOOGLE_CLIENT_ID") and live_env("GOOGLE_CLIENT_SECRET"))


def _sign(payload: str) -> str:
    key = hashlib.sha256(f"signin:{settings.secret}".encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()[:40]


def safe_next(raw: str | None) -> str:
    """Only paths on this site: never another host (an open redirect)."""
    path = raw or "/chat"
    # Browsers drop tabs and line breaks and read "\\" as "/", so "/<tab>/evil.example" would be another site.
    if not re.fullmatch(r"/(?!/)[^\\\s\x00-\x1f\x7f]*", path) or len(path) > 300:
        return "/chat"
    return path


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _unb64(text: str) -> str:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode()


def redirect_uri() -> str:
    return f"{settings.public_url.rstrip('/')}/api/engine/auth/google/callback"


async def _lock_out_strangers(session: AsyncSession, user: User) -> None:
    """Anyone can sign up with someone else's address. When its real owner proves it for the first time, whatever could
    let the other person back in goes: the password, every sign-in, and everything that was connected."""
    user.password_hash = None
    user.prefs = {}
    for device_id in (await session.scalars(select(Device.id).where(Device.user_id == user.id))).all():
        hub.forget(device_id)
    for table in (SessionRow, Device, ApiKey, AppConnection, AppSignIn, RepoLink, Routine, Skill):
        await session.execute(delete(table).where(table.user_id == user.id))
    observability.security_event("unconfirmed_account_reset", user=user.id)


async def member_for_email(session: AsyncSession, request: Request, email: str, name: str | None) -> tuple[User, str]:
    """Sign in the account for a proven address, creating it when it's new. Returns (user, session token)."""
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        raise ApiError(400, "invalid_email", "That email address isn't valid.")
    user = await session.scalar(select(User).where(User.email == email))
    current = await load_user(request, session)
    if user is None:
        if email.split("@", 1)[1] in DISPOSABLE_DOMAINS:
            raise ApiError(400, "disposable_email", "Please use a permanent email address.")
        ip = client_ip(request)
        await enforce(f"signup-day:{ip}", settings.signups_per_ip_per_day, 86_400,
                      "Too many new accounts from this network today. Please try again tomorrow.")
        if current is not None and current.is_guest:
            user = current  # the guest becomes the account: their chats stay
            await session.execute(delete(SessionRow).where(SessionRow.user_id == user.id))
        else:
            user = User(signup_ip=ip)
            session.add(user)
        user.email = email
        user.name = (name or "").strip()[:80] or None
        user.is_guest = False
        user.trial_remaining = 0
        user.plan_id = "free"
        user.referral_code = new_referral_code()
        user.last_daily_grant = credits.utc_today()
        user.streak_days = 1
        if settings.is_dev and not settings.admin_emails:
            has_admin = await session.scalar(select(func.count()).select_from(User).where(
                User.is_admin.is_(True), User.email.not_like("%@demo.test")))
            user.is_admin = not has_admin
        await session.flush()
    elif current is not None and current.is_guest and current.id != user.id:
        await session.execute(update(Conversation).where(Conversation.user_id == current.id).values(user_id=user.id))
        await session.execute(update(MediaFile).where(MediaFile.user_id == current.id).values(user_id=user.id))
        await session.execute(delete(SessionRow).where(SessionRow.user_id == current.id))
    if user.email_verified_at is None and user.password_hash and (current is None or current.id != user.id):
        await _lock_out_strangers(session, user)  # signed in as this account already: the same person confirms it
    if user.email_verified_at is None or (email in settings.admin_emails and not user.is_admin):
        await verification.welcome(session, user)  # Google or the link proved the address
    token = await open_session(session, user, request)
    await session.commit()
    await session.refresh(user)
    return user, token


@router.get("/providers")
async def providers() -> dict[str, Any]:
    return {"google": google_configured(), "email_link": True, "email_service": mailer.configured()}


# ------------------------------------------------------------------ Google
@router.get("/google/start")
async def google_start(request: Request, next: str | None = Query(default=None, max_length=300)) -> Response:
    if not google_configured():
        return RedirectResponse("/login?error=google_off", status_code=302)
    await enforce(f"google:{client_ip(request)}", 30, 3_600, "Too many sign-in attempts. Please wait a little.")
    nonce = secrets.token_urlsafe(24)
    expires = int(time.time()) + STATE_TTL_S
    target = safe_next(next)
    payload = f"{nonce}.{_b64(target)}.{expires}"
    params = {"client_id": live_env("GOOGLE_CLIENT_ID"), "redirect_uri": redirect_uri(), "response_type": "code",
              "scope": "openid email profile", "state": nonce, "prompt": "select_account"}
    response = RedirectResponse(f"{GOOGLE_AUTH}?{urlencode(params)}", status_code=302)
    response.set_cookie(STATE_COOKIE, f"{payload}.{_sign(payload)}", max_age=STATE_TTL_S, httponly=True,
                        samesite="lax", secure=settings.public_url.startswith("https://"), path="/")
    return response


@router.get("/google/callback")
async def google_callback(request: Request, code: str | None = Query(default=None, max_length=2000),
                          state: str | None = Query(default=None, max_length=200),
                          error: str | None = Query(default=None, max_length=200),
                          session: AsyncSession = Depends(get_session)) -> Response:
    def fail(reason: str) -> Response:
        out = RedirectResponse(f"/login?error={reason}", status_code=302)
        out.delete_cookie(STATE_COOKIE, path="/")
        return out

    if error:
        return fail("google_cancelled")
    parts = (request.cookies.get(STATE_COOKIE) or "").split(".")
    if len(parts) != 4 or not code or not state:
        return fail("google_failed")
    nonce, target_b64, expires, signature = parts
    payload = f"{nonce}.{target_b64}.{expires}"
    if (not hmac.compare_digest(signature, _sign(payload)) or not hmac.compare_digest(nonce, state)
            or not expires.isdigit() or int(expires) < time.time()):
        return fail("google_failed")
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            token = await http.post(GOOGLE_TOKEN, data={
                "code": code, "client_id": live_env("GOOGLE_CLIENT_ID"), "client_secret": live_env("GOOGLE_CLIENT_SECRET"),
                "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
            token.raise_for_status()
            access = token.json().get("access_token")
            info = await http.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {access}"})
            info.raise_for_status()
            profile = info.json()
    except (httpx.HTTPError, ValueError):
        return fail("google_failed")
    if not profile.get("email") or profile.get("email_verified") is not True:
        return fail("google_unverified")
    try:
        _, session_token = await member_for_email(session, request, str(profile["email"]), profile.get("name"))
    except ApiError:
        return fail("signup_blocked")
    out = RedirectResponse(safe_next(_unb64(target_b64)), status_code=302)
    out.delete_cookie(STATE_COOKIE, path="/")
    set_session_cookie(out, session_token)
    return out


# ------------------------------------------------------------------ email link
class LinkIn(BaseModel):
    email: str = Field(max_length=320)
    next: str | None = Field(default=None, max_length=300)
    turnstile_token: str | None = Field(default=None, max_length=4096)


class LinkVerifyIn(BaseModel):
    token: str = Field(min_length=20, max_length=1200)


def make_link_token(email: str, target: str, now: float | None = None) -> str:
    expires = int((time.time() if now is None else now) + LINK_TTL_S)
    payload = f"{_b64(email.lower())}.{_b64(target)}.{expires}.{secrets.token_urlsafe(12)}"
    return f"{payload}.{_sign(payload)}"


@router.post("/email-link")
async def email_link(body: LinkIn, request: Request) -> dict[str, Any]:
    ip = client_ip(request)
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise ApiError(400, "invalid_email", "Please enter a valid email address.")
    await enforce(f"email-link:ip:{ip}", 10, 3_600, "Too many sign-in emails from this network. Please try again later.")
    await enforce(f"email-link:to:{email}", 5, 3_600, "We've sent a few links already. Check your inbox and spam folder.")
    await captcha.verify(body.turnstile_token, ip)
    url = f"{settings.public_url.rstrip('/')}/login/link?token={make_link_token(email, safe_next(body.next))}"
    text = (f"Sign in to {settings.brand_name} with this link (it works once, for 15 minutes):\n\n{url}\n\n"
            "If you didn't ask for it, you can ignore this email.")
    sent = await mailer.send(email, f"Your {settings.brand_name} sign-in link", text)
    # Same answer whether or not an account exists: the form doesn't reveal who has one.
    return {"sent": sent, "dev_url": url if settings.private_here and not mailer.configured() else None}


@router.post("/email-link/verify")
async def email_link_verify(body: LinkVerifyIn, request: Request, response: Response,
                            session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await enforce(f"email-link-verify:{client_ip(request)}", 30, 3_600, "Too many attempts. Please wait a little.")
    parts = body.token.strip().split(".")
    invalid = ApiError(400, "invalid_link", "This sign-in link isn't valid. Ask for a new one.")
    if len(parts) != 5:
        raise invalid
    email_b64, target_b64, expires, nonce, signature = parts
    payload = ".".join(parts[:4])
    if not hmac.compare_digest(signature, _sign(payload)) or not expires.isdigit():
        raise invalid
    if int(expires) < time.time():
        raise ApiError(400, "expired_link", "This sign-in link has expired. Ask for a new one.")
    try:  # one use only
        await enforce(f"email-link-used:{nonce}", 1, LINK_TTL_S)
    except ApiError:
        raise ApiError(400, "used_link", "This sign-in link was already used. Ask for a new one.") from None
    try:
        email, target = _unb64(email_b64), _unb64(target_b64)
    except (ValueError, UnicodeDecodeError):
        raise invalid from None
    user, token = await member_for_email(session, request, email, None)
    set_session_cookie(response, token)
    return {"user": await user_payload(session, user), "next": safe_next(target)}
