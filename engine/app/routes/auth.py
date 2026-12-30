"""Accounts: guest sessions (3 free tries), email signup/login, logout, data export and deletion."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import captcha, credits, filestore, moderation, observability, uploads, verification
from ..config import settings
from ..db import get_session
from ..deps import SESSION_COOKIE, client_ip, load_user, require_member, require_user
from ..engine.prompts import INSTRUCTIONS_MAX
from ..errors import ApiError
from ..models import (
    Conversation, CreditLedger, MediaFile, Message, Referral, RoutingLog, SessionRow, Upload, UsageEvent, User, utcnow,
)
from ..plans import plan_for
from ..providers.registry import registry
from ..ratelimit import enforce
from ..security import hash_password, token_hash, verify_password
from .billing import monthly_drip
from .common import (
    DISPOSABLE_DOMAINS, EMAIL_RE, active_subscription, create_guest, new_referral_code, open_session, set_session_cookie,
    user_payload,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class SignupIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=8, max_length=200)
    name: str | None = Field(default=None, max_length=80)
    referral: str | None = Field(default=None, max_length=16)
    turnstile_token: str | None = Field(default=None, max_length=4096)


class VerifyIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


class DeleteIn(BaseModel):
    password: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=320)  # typed out by people who sign in without a password


SIGN_IN_FRESH_S = 15 * 60


class PrefsIn(BaseModel):
    auto_team: bool | None = None  # let hard questions use Team mode by themselves (paid plans)
    # Custom instructions: how the user wants every answer (language, tone, who they are). "" clears them.
    instructions: str | None = Field(default=None, max_length=INSTRUCTIONS_MAX)


def _clean_email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL_RE.match(email):
        raise ApiError(400, "invalid_email", "Please enter a valid email address.")
    if email.split("@", 1)[1] in DISPOSABLE_DOMAINS:
        raise ApiError(400, "disposable_email", "Please use a permanent email address.")
    return email


@router.get("/me")
async def me(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    user = await load_user(request, session)
    if user is None:
        return {"user": None}
    bonus = None
    if not user.is_guest:
        plan = plan_for(user.plan_id)
        changed = False
        if await credits.daily_grant(session, user, plan) is not None:
            bonus, changed = plan.daily_credits, True
        if await monthly_drip(session, user) is not None:
            changed = True
        if changed:
            await session.commit()
            await session.refresh(user)
    return {"user": await user_payload(session, user), "daily_bonus": bonus}


@router.get("/peek")
async def peek(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    """Is this a signed-in member? The web app asks on the server to open the chat straight away.
    Unlike /me it never grants the daily credits, so the app can still show them when it loads."""
    user = await load_user(request, session)
    return {"member": bool(user and not user.is_guest)}


@router.put("/prefs")
async def update_prefs(body: PrefsIn, user: User = Depends(require_member),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    prefs = dict(user.prefs or {})  # a new dict, so SQLAlchemy sees the JSON change
    if body.auto_team is not None:
        prefs["auto_team"] = body.auto_team
    if body.instructions is not None:
        text = body.instructions.strip()
        if text:
            # They go into every request, so they pass the same usage policy as a message.
            verdict = await moderation.check(
                text, openai_key=(registry.keys.acquire("openai").secret if registry.keys.has_usable("openai") else None),
                http=registry.http)
            if not verdict.allowed:
                raise ApiError(400, "blocked", "These instructions go against our usage policy, so they weren't saved.")
            prefs["instructions"] = text
        else:
            prefs.pop("instructions", None)
    user.prefs = prefs
    await session.commit()
    return {"user": await user_payload(session, user)}


@router.post("/guest")
async def guest(request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    user = await load_user(request, session)
    if user is None:
        user = await create_guest(session, request)
        token = await open_session(session, user, request)
        await session.commit()
        set_session_cookie(response, token)
    return {"user": await user_payload(session, user)}


@router.post("/signup")
async def signup(body: SignupIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    ip = client_ip(request)
    await enforce(f"signup:{ip}", 5, 3_600, "Too many sign-ups from this network. Please try again later.")
    await captcha.verify(body.turnstile_token, ip)
    email = _clean_email(body.email)
    if await session.scalar(select(User.id).where(User.email == email)):
        raise ApiError(409, "email_taken", "An account with this email already exists. Log in instead.")
    await enforce(f"signup-day:{ip}", settings.signups_per_ip_per_day, 86_400,
                  "Too many new accounts from this network today. Please try again tomorrow.")

    current = await load_user(request, session)
    password_hash = await asyncio.to_thread(hash_password, body.password)
    if current is not None and current.is_guest:
        user = current  # upgrade the guest in place: their chats come along
        await session.execute(delete(SessionRow).where(SessionRow.user_id == user.id))
    else:
        user = User(signup_ip=ip)
        session.add(user)
    user.email = email
    user.password_hash = password_hash
    user.name = (body.name or "").strip() or None
    user.is_guest = False
    user.trial_remaining = 0
    user.plan_id = "free"
    user.referral_code = new_referral_code()
    user.last_daily_grant = credits.utc_today()  # daily credits start tomorrow
    user.streak_days = 1
    # Admin rights from ADMIN_EMAILS arrive with email confirmation (verification.welcome), so
    # nobody gets them by signing up first with an address they don't own.
    if settings.is_dev and not settings.admin_emails:
        # Local development: the first real account becomes the admin (seeded @demo.test accounts don't count).
        has_admin = await session.scalar(select(func.count()).select_from(User).where(
            User.is_admin.is_(True), User.email.not_like("%@demo.test")))
        user.is_admin = not has_admin
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ApiError(409, "email_taken", "An account with this email already exists. Log in instead.") from None

    code = (body.referral or "").strip().upper()
    if code:
        referrer = await session.scalar(select(User).where(User.referral_code == code, User.id != user.id))
        if referrer is not None and referrer.signup_ip != ip:
            # Both sides get their credits when this address is confirmed.
            session.add(Referral(referrer_id=referrer.id, referee_id=user.id, credits_granted=0))
            await session.flush()
    if not settings.require_email_verification:
        await verification.welcome(session, user, proven=False)

    token = await open_session(session, user, request)
    await session.commit()
    await session.refresh(user)
    set_session_cookie(response, token)
    sent = await verification.send_link(user) if verification.is_pending(user) else None
    return {"user": await user_payload(session, user), "verification": sent}


@router.post("/verify-email")
async def verify_email(body: VerifyIn, request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Confirm an address from the emailed link. Works from any browser; it doesn't sign anyone in."""
    await enforce(f"verify:{client_ip(request)}", 20, 3_600, "Too many attempts. Please wait a little and try again.")
    token = verification.parse_token(body.token)
    user = await session.get(User, token.user_id) if token else None
    if token is None or user is None or user.is_guest or not verification.signature_ok(token, user):
        raise ApiError(400, "invalid_token", "This link isn't valid. Open the newest email we sent, or ask for a new link.")
    already = user.email_verified_at is not None
    if not already:
        if token.expired:
            raise ApiError(400, "expired_token", "This link has expired. Sign in and ask for a new one.")
        await verification.welcome(session, user)
        await session.commit()
        await session.refresh(user)
    current = await load_user(request, session)
    signed_in = current is not None and current.id == user.id
    return {"ok": True, "already_verified": already, "user": await user_payload(session, user) if signed_in else None}


@router.post("/resend-verification")
async def resend_verification(request: Request, user: User = Depends(require_member)) -> dict[str, Any]:
    if not verification.is_pending(user):
        return {"sent": False, "already_verified": True, "dev_url": None}
    await enforce(f"verify-resend:{user.id}", 3, 3_600,
                  "We've sent a few links already. Check your spam folder, or try again in an hour.")
    await enforce(f"verify-resend-ip:{client_ip(request)}", 10, 3_600)
    return {**await verification.send_link(user), "already_verified": False}


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    ip = client_ip(request)
    email = body.email.strip().lower()
    await enforce(f"login:ip:{ip}", 12, 300, "Too many login attempts. Please wait a few minutes.")
    await enforce(f"login:email:{email}", 8, 900, "Too many login attempts for this account. Please wait a few minutes.")
    user = await session.scalar(select(User).where(User.email == email))
    ok = await asyncio.to_thread(verify_password, body.password, user.password_hash if user else None)
    if email.endswith("@demo.test") and not settings.private_here:
        ok = False  # demo accounts are for trying Lumisk on this computer, never for someone on the network
    if user is None or not ok:
        observability.security_event("login_failed", user=user.id if user else "unknown")
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")

    current = await load_user(request, session)
    if current is not None and current.is_guest and current.id != user.id:
        # Keep what the visitor did before logging in.
        await session.execute(update(Conversation).where(Conversation.user_id == current.id).values(user_id=user.id))
        await session.execute(update(MediaFile).where(MediaFile.user_id == current.id).values(user_id=user.id))
        await session.execute(delete(SessionRow).where(SessionRow.user_id == current.id))
    token = await open_session(session, user, request)
    await session.commit()
    set_session_cookie(response, token)
    return {"user": await user_payload(session, user)}


@router.post("/logout")
async def logout(request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await session.execute(delete(SessionRow).where(SessionRow.id == token_hash(token)))
        await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/export")
async def export_data(user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> Response:
    """Everything we store about the user, as JSON (privacy: right of access)."""
    convs = (await session.execute(select(Conversation).where(Conversation.user_id == user.id))).scalars().all()
    data: dict[str, Any] = {
        "profile": {"email": user.email, "name": user.name, "plan": user.plan_id, "credits": user.credits,
                    "created_at": user.created_at.isoformat()},
        "conversations": [],
        "credit_ledger": [],
    }
    for conv in convs:
        msgs = (await session.execute(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )).scalars().all()
        data["conversations"].append({
            "id": conv.id, "title": conv.title, "created_at": conv.created_at.isoformat(),
            "messages": [{"role": m.role, "content": m.content, "created_at": m.created_at.isoformat()} for m in msgs],
        })
    ledger = (await session.execute(
        select(CreditLedger).where(CreditLedger.user_id == user.id).order_by(CreditLedger.created_at)
    )).scalars().all()
    data["credit_ledger"] = [{"delta": e.delta, "balance_after": e.balance_after, "kind": e.kind,
                              "created_at": e.created_at.isoformat()} for e in ledger]
    files = (await session.execute(
        select(Upload).where(Upload.user_id == user.id).order_by(Upload.created_at)
    )).scalars().all()
    # The original files can be downloaded one by one in Settings → Files.
    data["files"] = [{"id": f.id, "name": f.name, "kind": f.kind, "mime": f.mime, "size": f.size,
                      "created_at": f.created_at.isoformat(), "extracted_text": f.text} for f in files]
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="my-data.json"'},
    )


@router.post("/delete-account")
async def delete_account(body: DeleteIn, request: Request, response: Response, user: User = Depends(require_user),
                         session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    """Permanently delete the account and its data (privacy: right to erasure)."""
    if not user.is_guest and not user.password_hash:
        # They sign in with Google or an emailed link: having just done that takes the password's place.
        if body.email.strip().lower() != user.email:
            raise ApiError(401, "invalid_credentials", "Type your account's email address to confirm.")
        row = await session.get(SessionRow, token_hash(request.cookies.get(SESSION_COOKIE) or ""))
        if row is None or (utcnow() - row.created_at).total_seconds() > SIGN_IN_FRESH_S:
            raise ApiError(403, "sign_in_again", "To be sure it's you, log out, sign in again, and then delete your account "
                                                 "within 15 minutes.")
    elif not user.is_guest:
        await enforce(f"delete-account:{user.id}", 8, 900, "Too many tries. Please wait a few minutes.")
        ok = await asyncio.to_thread(verify_password, body.password, user.password_hash)
        if not ok:
            raise ApiError(401, "invalid_credentials", "Password is incorrect.")
    sub = await active_subscription(session, user.id)
    if sub is not None and sub.provider == "stripe" and not sub.cancel_at_period_end:
        # Deleting the user row would leave Stripe charging a card nobody can manage any more.
        raise ApiError(409, "active_subscription",
                       "Cancel your subscription in the billing portal first, then delete your account.")
    await session.execute(update(RoutingLog).where(RoutingLog.user_id == user.id).values(user_id=None))
    await session.execute(update(UsageEvent).where(UsageEvent.user_id == user.id).values(user_id=None))
    user_id = user.id
    pictures = await filestore.pictures_of(session, user_id)
    await session.delete(user)  # cascades: sessions, conversations, messages, ledger, subscriptions, tasks, uploads
    await session.commit()
    await asyncio.to_thread(uploads.remove_user_files, user_id)
    for name in pictures:
        await filestore.delete(filestore.MEDIA, name)
    observability.security_event("account_deleted", user=user_id)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}
