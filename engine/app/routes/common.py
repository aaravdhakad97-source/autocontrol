"""Shared helpers for routes: sessions, guests, the user payload."""
from __future__ import annotations

import re
import secrets
from datetime import timedelta
from typing import Any

from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..deps import SESSION_COOKIE, SESSION_DAYS, client_ip
from ..errors import ApiError
from ..models import SessionRow, Subscription, User, utcnow
from ..plans import allowance, plan_for
from ..ratelimit import enforce
from ..security import new_token, token_hash

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[a-z]{2,}$", re.I)
DISPOSABLE_DOMAINS = {
    "mailinator.com", "10minutemail.com", "guerrillamail.com", "guerrillamail.net", "tempmail.com", "temp-mail.org",
    "yopmail.com", "trashmail.com", "sharklasers.com", "getnada.com", "dispostable.com", "maildrop.cc",
    "throwawaymail.com", "fakeinbox.com", "mintemail.com", "mohmal.com", "emailondeck.com", "tempmailo.com",
    "minuteinbox.com", "moakt.com", "spamgourmet.com", "mailnesia.com", "tmpmail.org", "burnermail.io",
}


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_DAYS * 86_400, httponly=True, samesite="lax",
        secure=not settings.is_dev, path="/",
    )


async def open_session(session: AsyncSession, user: User, request: Request) -> str:
    """Create a server-side session row; returns the raw cookie token (only its hash is stored)."""
    token = new_token()
    session.add(SessionRow(
        id=token_hash(token), user_id=user.id, expires_at=utcnow() + timedelta(days=SESSION_DAYS),
        ip=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:300],
    ))
    return token


async def create_guest(session: AsyncSession, request: Request) -> User:
    ip = client_ip(request)
    await enforce(
        f"guest-new:{ip}", settings.guests_per_ip_per_day, 86_400,
        "Too many new sessions from this network today. Create a free account to keep going.",
    )
    user = User(is_guest=True, plan_id="free", credits=0, trial_remaining=settings.guest_trial_messages, signup_ip=ip)
    session.add(user)
    await session.flush()
    return user


def new_referral_code() -> str:
    return "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))


async def active_subscription(session: AsyncSession, user_id: str) -> Subscription | None:
    return await session.scalar(
        select(Subscription)
        .where(Subscription.user_id == user_id, Subscription.status.in_(("active", "trialing", "past_due")))
        .order_by(Subscription.created_at.desc())
        .limit(1)
    )


async def user_payload(session: AsyncSession, user: User) -> dict[str, Any]:
    plan = plan_for(user.plan_id, user.is_guest)
    sub = None if user.is_guest else await active_subscription(session, user.id)
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "is_guest": user.is_guest,
        "is_admin": user.is_admin,
        "has_password": user.password_hash is not None,
        "email_verified": user.email_verified_at is not None,
        # True while the account must still confirm its email before it can use credits.
        "needs_verification": settings.require_email_verification and not user.is_guest and user.email_verified_at is None,
        "plan_id": plan.id,
        "plan_name": plan.name,
        "model_tiers": sorted(plan.model_tiers | ({"premium", "frontier"} if user.is_admin else set())),
        "team_mode": plan.team_mode,
        # Hard questions use Team mode by themselves (more credits, better answers); the user's switch.
        "auto_team": bool((user.prefs or {}).get("auto_team", True)),
        "instructions": "" if user.is_guest else str((user.prefs or {}).get("instructions") or ""),
        "auto_team_available": (settings.auto_team in ("hard", "always") and plan.team_mode and not user.is_guest
                                and (plan.price_month > 0 or user.is_admin)),
        "credits": user.credits,
        "allowance": allowance(plan),
        "trial_remaining": user.trial_remaining if user.is_guest else None,
        "streak_days": user.streak_days,
        "referral_code": user.referral_code,
        "created_at": user.created_at.isoformat() + "Z" if user.created_at else None,
        "subscription": {
            "plan_id": sub.plan_id,
            "interval": sub.interval,
            "status": sub.status,
            "provider": sub.provider,
            "current_period_end": sub.current_period_end.isoformat() + "Z" if sub.current_period_end else None,
            "cancel_at_period_end": sub.cancel_at_period_end,
        } if sub else None,
    }


def require_confirmed_email(user: User) -> None:
    """Members must confirm their email before any model runs for them (guests use free tries)."""
    if settings.require_email_verification and not user.is_guest and user.email_verified_at is None:
        raise ApiError(403, "email_unverified",
                       f"Confirm your email first: open the link we sent to {user.email}. "
                       "Your free credits arrive as soon as you do.", {"verify": True})


def tiers_for(user: User) -> frozenset[str]:
    plan = plan_for(user.plan_id, user.is_guest)
    return frozenset(plan.model_tiers | ({"premium", "frontier"} if user.is_admin else set()))
