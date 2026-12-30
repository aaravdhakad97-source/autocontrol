"""Email verification.

A link carries `<user id>.<expiry>.<signature>`; the signature covers the user id, the
email address and the expiry, so a link stops working when it expires or the address
changes, and nothing has to be stored. Free credits (sign-up and referral) and admin
rights from ADMIN_EMAILS arrive only once the address is confirmed.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import credits, mailer
from .config import settings
from .models import Referral, User, utcnow
from .plans import REFERRAL_CREDITS, plan_for

TOKEN_TTL_S = 3 * 86_400
_KEY = hashlib.sha256(f"verify-email:{settings.secret}".encode()).digest()


@dataclass(frozen=True)
class Token:
    user_id: str
    expires: int
    signature: str

    @property
    def expired(self) -> bool:
        return self.expires < time.time()


def _sign(user_id: str, email: str, expires: int) -> str:
    return hmac.new(_KEY, f"{user_id}:{email.lower()}:{expires}".encode(), hashlib.sha256).hexdigest()[:40]


def make_token(user: User, now: float | None = None) -> str:
    expires = int((time.time() if now is None else now) + TOKEN_TTL_S)
    return f"{user.id}.{expires}.{_sign(user.id, user.email or '', expires)}"


def parse_token(raw: str) -> Token | None:
    parts = (raw or "").strip().split(".")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[0].isalnum():
        return None
    return Token(parts[0], int(parts[1]), parts[2])


def signature_ok(token: Token, user: User) -> bool:
    return bool(user.email) and hmac.compare_digest(token.signature, _sign(user.id, user.email or "", token.expires))


def is_pending(user: User) -> bool:
    """True when this account must still confirm its email before using credits."""
    return settings.require_email_verification and not user.is_guest and user.email_verified_at is None


async def welcome(session: AsyncSession, user: User, proven: bool = True) -> None:
    """Mark the address confirmed and hand out what was waiting for it. Safe to call twice:
    every grant has an idempotency key. `proven` is False when nobody checked that the address is theirs."""
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    if user.email and user.email in settings.admin_emails and (proven or settings.is_dev):
        user.is_admin = True
    plan = plan_for("free")
    await credits.grant(session, user.id, plan.signup_credits, "signup", idem_key=f"signup:{user.id}", note="Welcome credits")
    referral = await session.scalar(select(Referral).where(Referral.referee_id == user.id))
    if referral is not None and not referral.credits_granted and await session.get(User, referral.referrer_id):
        await credits.grant(session, referral.referrer_id, REFERRAL_CREDITS, "referral", idem_key=f"referral:{user.id}",
                            note="A friend joined with your link")
        await credits.grant(session, user.id, REFERRAL_CREDITS, "referral", idem_key=f"referral-bonus:{user.id}",
                            note="Joined with a referral link")
        referral.credits_granted = REFERRAL_CREDITS
    await session.flush()


def link_for(user: User) -> str:
    return f"{settings.public_url}/verify?token={make_token(user)}"


async def send_link(user: User) -> dict[str, Any]:
    """Email the confirmation link. Without an email service the link is returned to
    the browser instead, but only when nobody except this computer can open Lumisk."""
    url = link_for(user)
    brand = settings.brand_name
    text = (
        f"Confirm your email for {brand}\n\n"
        f"Open this link to confirm your address and unlock your free credits:\n{url}\n\n"
        f"The link works for 3 days. If you didn't create a {brand} account, ignore this email."
    )
    safe_url = html.escape(url, quote=True)
    body = (
        f'<div style="font-family:system-ui,sans-serif;max-width:480px;margin:auto;padding:24px;color:#111">'
        f"<h2 style=\"margin:0 0 12px\">Confirm your email</h2>"
        f"<p>Open the link below to confirm your address and unlock your free {html.escape(brand)} credits.</p>"
        f'<p><a href="{safe_url}" style="display:inline-block;background:#7c3aed;color:#fff;padding:10px 18px;'
        f'border-radius:10px;text-decoration:none">Confirm email</a></p>'
        f'<p style="color:#555;font-size:13px">Or paste this into your browser:<br>{safe_url}</p>'
        f'<p style="color:#555;font-size:13px">The link works for 3 days. If you didn\'t create an account, ignore this email.</p>'
        f"</div>"
    )
    sent = await mailer.send(user.email or "", f"Confirm your email for {brand}", text, body)
    dev_url = url if settings.private_here and not mailer.configured() else None
    return {"sent": sent, "dev_url": dev_url}
