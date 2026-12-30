"""Plans, Stripe Checkout/Portal and webhooks, credit ledger.

Stripe is called over plain HTTPS (no SDK needed). Webhooks are verified with the
signing secret, de-duplicated by event id, and every credit grant carries an
idempotency key, so retries and out-of-order delivery are safe.

Without STRIPE_SECRET_KEY on a development machine, checkout runs in clearly
labelled *test mode*: the plan activates instantly and no payment is taken.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from .. import alerts, credits, mailer, numbers, observability
from ..config import settings
from ..db import IS_SQLITE, get_session
from ..deps import require_member, require_user
from ..engine.context import spawn
from ..errors import ApiError
from ..models import CreditLedger, StripeEvent, Subscription, User, utcnow
from ..plans import MIN_CREDITS, PLANS, REFERRAL_CREDITS, STRATEGY_MIN, TOPUPS, UPI_AUTOPAY_MAX, USD_PER_CREDIT
from ..providers.registry import registry
from .common import active_subscription

log = logging.getLogger("engine.billing")
router = APIRouter(prefix="/billing", tags=["billing"])


class CheckoutIn(BaseModel):
    plan_id: str | None = Field(default=None, max_length=32)
    interval: str = Field(default="month", max_length=8)
    topup_id: str | None = Field(default=None, max_length=32)
    seats: int = Field(default=1, ge=1, le=500)
    currency: Literal["usd", "inr"] = "usd"
    method: Literal["upi"] | None = None  # None: Stripe offers what is switched on in its dashboard


def _ts(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OSError):
        return None


def _flatten(data: Any, prefix: str = "") -> dict[str, str]:
    """Nested dict -> Stripe's form encoding (line_items[0][price_data][currency]=usd)."""
    out: dict[str, str] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            out.update(_flatten(value, f"{prefix}[{key}]" if prefix else str(key)))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            out.update(_flatten(value, f"{prefix}[{index}]"))
    elif isinstance(data, bool):
        out[prefix] = "true" if data else "false"
    elif data is not None:
        out[prefix] = str(data)
    return out


async def _stripe(method: str, path: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    assert registry.http is not None
    resp = await registry.http.request(
        method, f"https://api.stripe.com/v1/{path}", data=_flatten(data) if data else None,
        auth=(settings.stripe_secret_key, ""), timeout=20,
    )
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    if resp.status_code >= 400:
        log.warning("Stripe %s %s failed: %s %s", method, path, resp.status_code, (payload.get("error") or {}).get("message"))
        raise ApiError(502, "billing_error", "The payment provider returned an error. Please try again.")
    return payload


def verify_signature(payload: bytes, header: str, secret: str, tolerance: int = 300) -> bool:
    timestamp, signatures = None, []
    for item in header.split(","):
        key, _, value = item.strip().partition("=")
        if key == "t":
            timestamp = value
        elif key == "v1":
            signatures.append(value)
    if not timestamp or not signatures:
        return False
    try:
        if abs(time.time() - int(timestamp)) > tolerance:
            return False
    except ValueError:
        return False
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in signatures)


# ------------------------------------------------------------------ subscriptions
ENDED = ("canceled", "incomplete_expired")  # Stripe never reopens these; events can arrive late or out of order


async def upsert_subscription(session: AsyncSession, user: User, external_id: str | None, plan_id: str | None,
                              interval: str, status: str, provider: str = "stripe", seats: int = 1) -> Subscription:
    row = None
    if external_id:
        find = select(Subscription).where(Subscription.external_id == external_id)
        row = await session.scalar(find)
        if row is None:
            # Stripe sends several messages about a new plan in the same moment. The id comes from Stripe's own,
            # so only one of them can save it; the others wait for that and use the same row.
            insert = sqlite.insert if IS_SQLITE else postgresql.insert
            await session.execute(insert(Subscription).values(
                id=hashlib.sha256(external_id.encode()).hexdigest()[:32], user_id=user.id, external_id=external_id,
                plan_id=plan_id if plan_id in PLANS else "pro", interval="year" if interval == "year" else "month",
                status=status, provider=provider).on_conflict_do_nothing())
            row = await session.scalar(find)
    if row is None:
        row = Subscription(user_id=user.id, plan_id=plan_id if plan_id in PLANS else "pro",
                           interval="year" if interval == "year" else "month", status=status, provider=provider,
                           external_id=external_id)
        session.add(row)
        await session.flush()
    if row.status in ENDED and provider == "stripe":
        return row  # a late or repeated message must not bring an ended subscription back
    row.status = status
    if plan_id in PLANS:
        row.plan_id = plan_id
    if status in ("active", "trialing", "past_due"):
        user.plan_id = row.plan_id
    return row


async def grant_month(session: AsyncSession, user: User, sub: Subscription, idem_key: str, seats: int = 1) -> int | None:
    plan = PLANS.get(sub.plan_id)
    if plan is None or not plan.monthly_credits:
        return None
    return await credits.grant(session, user.id, plan.monthly_credits * max(1, seats), "subscription",
                               idem_key=idem_key, note=f"{plan.name} monthly credits")


async def monthly_drip(session: AsyncSession, user: User) -> int | None:
    """Yearly and test-mode plans get their credits once per calendar month."""
    sub = await active_subscription(session, user.id)
    if sub is None or not (sub.interval == "year" or sub.provider == "dev"):
        return None
    return await grant_month(session, user, sub, f"sub-month:{sub.id}:{utcnow():%Y-%m}")


# ------------------------------------------------------------------------ UPI
_upi: dict[str, Any] = {"on": False, "checked": 0.0}


def stripe_test() -> bool:
    """A Stripe test key: its checkout pages work, but no real money moves."""
    return settings.stripe_secret_key.startswith(("sk_test_", "rk_test_"))


async def _look_up_upi() -> None:
    try:
        rows = (await _stripe("GET", "payment_method_configurations")).get("data") or []
        _upi["on"] = any((row.get("upi") or {}).get("available") for row in rows
                         if row.get("is_default") and not row.get("application"))
    except Exception as exc:  # noqa: BLE001 - only decides whether the page mentions UPI
        log.info("Couldn't check whether UPI is on: %s", type(exc).__name__)


def upi_on() -> bool:
    """Can this Stripe account take UPI? Test accounts always can. For a live one it is looked up in the
    background, at most once a minute."""
    if stripe_test():
        return True
    if settings.stripe_enabled and time.monotonic() - _upi["checked"] > 60:
        _upi["checked"] = time.monotonic()
        spawn(_look_up_upi())
    return settings.stripe_enabled and bool(_upi["on"])


async def _check_same_currency(user: User, currency: str) -> None:
    """Stripe bills one customer's plans in one currency."""
    customer = await _stripe("GET", f"customers/{user.stripe_customer_id}")
    if customer.get("currency") not in (None, currency):
        now = "rupees" if customer["currency"] == "inr" else "dollars"
        raise ApiError(409, "other_currency", f"Your current plan is billed in {now}. Choose {now} here too, or cancel that plan first.")


# ------------------------------------------------------------------------ routes
@router.get("/plans")
async def plans() -> dict[str, Any]:
    practice = (not settings.stripe_enabled) and settings.is_dev
    return {
        "plans": [p.public() for p in PLANS.values()],
        "topups": TOPUPS,
        "credit_costs": MIN_CREDITS,
        "strategy_min": STRATEGY_MIN,
        "usd_per_credit": USD_PER_CREDIT,
        "referral_credits": REFERRAL_CREDITS,
        "stripe_enabled": settings.stripe_enabled,
        "stripe_test": stripe_test(),
        "upi": practice or upi_on(),
        "upi_autopay_max": UPI_AUTOPAY_MAX,
        "test_mode": practice,
    }


@router.post("/checkout")
async def checkout(body: CheckoutIn, user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    topup = next((t for t in TOPUPS if t["id"] == body.topup_id), None) if body.topup_id else None
    plan = None if topup else PLANS.get(body.plan_id or "")
    if topup is None and (plan is None or plan.id == "free"):
        raise ApiError(400, "invalid_plan", "Choose a paid plan or a credit pack.")
    interval = "year" if body.interval == "year" else "month"
    seats = body.seats if plan is not None and plan.per_seat else 1
    base = settings.public_url
    upi = body.method == "upi"
    if upi and body.currency != "inr":
        raise ApiError(400, "upi_needs_rupees", "UPI payments are in rupees. Choose rupees to pay with UPI.")
    too_big = plan is not None and body.currency == "inr" and plan.price("inr", interval) * seats > UPI_AUTOPAY_MAX
    if upi and too_big:
        raise ApiError(400, "upi_limit", "UPI can't renew payments over \u20b915,000 by itself. Choose monthly, or pay by card.")

    if settings.stripe_enabled:
        if topup is not None:
            meta = {"user_id": user.id, "topup_id": topup["id"], "credits": topup["credits"]}
            data: dict[str, Any] = {
                "mode": "payment", "client_reference_id": user.id,
                "success_url": f"{base}/chat?checkout=success", "cancel_url": f"{base}/pricing?checkout=cancelled",
                "line_items": [{"quantity": 1, "price_data": {"currency": body.currency,
                                                              "unit_amount": topup["price_inr" if body.currency == "inr" else "price_cents"],
                                                              "product_data": {"name": f"{settings.brand_name} {topup['label']}"}}}],
                "metadata": meta, "payment_intent_data": {"metadata": meta},
            }
        else:
            assert plan is not None
            amount = plan.price(body.currency, interval)
            current = await active_subscription(session, user.id) if user.stripe_customer_id else None
            if current is not None and current.provider == "stripe":
                await _check_same_currency(user, body.currency)
            meta = {"user_id": user.id, "plan_id": plan.id, "interval": interval, "seats": seats}
            data = {
                "mode": "subscription", "client_reference_id": user.id, "allow_promotion_codes": True,
                "success_url": f"{base}/chat?checkout=success", "cancel_url": f"{base}/pricing?checkout=cancelled",
                "line_items": [{"quantity": seats, "price_data": {
                    "currency": body.currency, "unit_amount": amount,
                    "recurring": {"interval": interval},
                    "product_data": {"name": f"{settings.brand_name} {plan.name}"},
                }}],
                "metadata": meta, "subscription_data": {"metadata": meta},
            }
            if too_big:
                data["allowed_payment_method_types"] = ["card"]
        if upi:
            data["allowed_payment_method_types"] = ["upi"]
            data["cancel_url"] = f"{base}/pay?checkout=cancelled"
        if user.stripe_customer_id:
            data["customer"] = user.stripe_customer_id
        else:
            data["customer_email"] = user.email
        try:
            result = await _stripe("POST", "checkout/sessions", data)
        except ApiError:
            if upi:
                raise ApiError(502, "upi_unavailable", "UPI isn't available right now. Please try again, or pay by card.") from None
            raise
        return {"url": result.get("url")}

    if not settings.is_dev:
        raise ApiError(503, "billing_unavailable", "Payments aren't set up yet. Please check back soon.")
    # ---- Test mode: local development without Stripe. Nothing is charged. ----
    if topup is not None:
        await credits.grant(session, user.id, topup["credits"], "topup", idem_key=f"dev-topup:{uuid.uuid4().hex}",
                            note=f"Test-mode {topup['label']} (no payment taken)")
    else:
        assert plan is not None
        current = await active_subscription(session, user.id)
        if current is not None:
            current.status = "canceled"
        sub = await upsert_subscription(session, user, None, plan.id, interval, "active", provider="dev", seats=seats)
        sub.current_period_end = utcnow() + timedelta(days=365 if interval == "year" else 30)
        await grant_month(session, user, sub, f"sub-month:{sub.id}:{utcnow():%Y-%m}", seats)
    await session.commit()
    return {"url": "/chat?checkout=success", "test_mode": True}


@router.post("/portal")
async def portal(user: User = Depends(require_member)) -> dict[str, Any]:
    if settings.stripe_enabled:
        if not user.stripe_customer_id:
            raise ApiError(400, "no_billing_account", "You don't have a billing account yet.")
        result = await _stripe("POST", "billing_portal/sessions",
                               {"customer": user.stripe_customer_id, "return_url": f"{settings.public_url}/settings"})
        return {"url": result.get("url")}
    return {"url": "/settings#billing", "test_mode": True}


@router.post("/cancel")
async def cancel_test_subscription(user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    """Test mode only. With Stripe, cancellation happens in the billing portal."""
    if settings.stripe_enabled:
        raise ApiError(400, "use_portal", "Manage your subscription from the billing portal.")
    sub = await active_subscription(session, user.id)
    if sub is not None:
        sub.status = "canceled"
        user.plan_id = "free"
        await session.commit()
    return {"ok": True}


@router.get("/usage")
async def usage(user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """What the last 30 days brought, and which plan fits the way this person really uses it."""
    return await numbers.member_summary(session, user)


@router.get("/ledger")
async def ledger(user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.execute(
        select(CreditLedger).where(CreditLedger.user_id == user.id).order_by(CreditLedger.created_at.desc()).limit(60)
    )).scalars().all()
    return {"entries": [{"delta": r.delta, "balance_after": r.balance_after, "kind": r.kind, "note": r.note,
                         "task_id": r.task_id, "created_at": r.created_at.isoformat() + "Z"} for r in rows]}


# ---------------------------------------------------------------------- webhooks
@router.post("/webhook")
async def webhook(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if not settings.stripe_webhook_secret:
        raise ApiError(503, "webhooks_disabled", "Stripe webhooks are not configured.")
    payload = await request.body()
    if not verify_signature(payload, request.headers.get("stripe-signature", ""), settings.stripe_webhook_secret):
        raise ApiError(400, "bad_signature", "Invalid webhook signature.")
    event = json.loads(payload)
    if await session.get(StripeEvent, event["id"]):
        return {"received": True, "duplicate": True}
    kind = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):  # bank payments clear later
        await _on_checkout(session, obj)
    elif kind == "invoice.paid":
        await _on_invoice_paid(session, obj)
    elif kind == "invoice.payment_failed":
        await _on_payment_failed(session, obj)
    elif kind == "charge.refunded":
        await _on_refund(session, obj)
    elif kind == "charge.dispute.created":
        await _on_dispute(session, obj)
    elif kind in ("customer.subscription.created", "customer.subscription.updated"):
        await _on_subscription(session, obj)
    elif kind == "customer.subscription.deleted":
        await _on_subscription(session, obj, deleted=True)
    session.add(StripeEvent(id=event["id"], type=kind[:80]))
    await session.commit()
    return {"received": True}


async def _account(session: AsyncSession, user_id: str) -> User | None:
    """The account, held until this message is saved. Every message takes the account first, so several about
    one customer wait for each other instead of blocking each other (Postgres; SQLite writes one at a time)."""
    return await session.get(User, user_id, with_for_update=True)


async def _user_from(session: AsyncSession, meta: dict[str, Any], customer: str | None) -> User | None:
    if meta.get("user_id"):
        user = await _account(session, str(meta["user_id"]))
        if user is not None:
            return user
    if customer:
        return await session.scalar(select(User).where(User.stripe_customer_id == customer).with_for_update())
    return None


async def _on_checkout(session: AsyncSession, obj: dict[str, Any]) -> None:
    meta = obj.get("metadata") or {}
    user = await _user_from(session, {"user_id": meta.get("user_id") or obj.get("client_reference_id")}, obj.get("customer"))
    if user is None:
        log.warning("Checkout %s without a known user", obj.get("id"))
        return
    if obj.get("customer") and not user.stripe_customer_id:
        user.stripe_customer_id = obj["customer"]
    if obj.get("mode") == "payment" and meta.get("topup_id"):
        if obj.get("payment_status") == "paid":
            await credits.grant(session, user.id, int(meta.get("credits", 0)), "topup", idem_key=f"topup:{obj['id']}",
                                note=f"Credit pack {meta['topup_id']}")
    elif obj.get("mode") == "subscription" and obj.get("subscription"):
        if obj.get("payment_status") == "unpaid":
            return  # still clearing: the plan starts when the money arrives (invoice.paid)
        new = await upsert_subscription(session, user, obj["subscription"], meta.get("plan_id"),
                                        meta.get("interval", "month"), "active")
        await _end_other_subscriptions(session, user, new)


async def _end_other_subscriptions(session: AsyncSession, user: User, keep: Subscription) -> None:
    """Switching plans goes through a new Checkout; the old subscription is cancelled with a
    prorated credit for its unused time, so nobody pays for two plans at once."""
    others = (await session.execute(select(Subscription).where(
        Subscription.user_id == user.id, Subscription.id != keep.id,
        Subscription.status.in_(("active", "trialing", "past_due"))))).scalars().all()
    for old in others:
        if old.provider == "stripe" and old.external_id and old.external_id != keep.external_id:
            try:
                await _stripe("DELETE", f"subscriptions/{old.external_id}?prorate=true")
            except ApiError:
                log.warning("Couldn't cancel the previous subscription %s after a plan switch", old.external_id)
                spawn(alerts.send_alert("Plan switch needs a look",
                                        "A customer switched plans but the old Stripe subscription couldn't be "
                                        "cancelled automatically. Cancel it in the Stripe dashboard.", http=registry.http))
                continue
        old.status = "canceled"


async def _on_payment_failed(session: AsyncSession, inv: dict[str, Any]) -> None:
    """A renewal didn't go through. Stripe retries the card for a while; the plan stays until
    it gives up (then customer.subscription.deleted moves the account to Free)."""
    parent = (inv.get("parent") or {}).get("subscription_details") or {}
    sub_id = inv.get("subscription") or parent.get("subscription")
    row = await session.scalar(select(Subscription).where(Subscription.external_id == sub_id)) if sub_id else None
    if row is not None and row.status in ("active", "trialing"):
        row.status = "past_due"
    user = await session.get(User, row.user_id) if row is not None else await _user_from(session, {}, inv.get("customer"))
    if user is not None and user.email:
        email = user.email
        spawn(mailer.send(
            email, f"Your {settings.brand_name} payment didn't go through",
            f"We couldn't charge your card for your {settings.brand_name} plan. Stripe will try again over the next few days.\n\n"
            f"To keep your plan, update your card: {settings.public_url}/settings#billing\n",
        ))


async def _on_refund(session: AsyncSession, charge: dict[str, Any]) -> None:
    """Refunded credit packs take back their unused credits (never below a zero balance). A plan that is refunded in
    full ends; a part of the money back changes nothing."""
    amount, refunded = int(charge.get("amount") or 0), int(charge.get("amount_refunded") or 0)
    if amount <= 0 or refunded <= 0:
        return
    meta = charge.get("metadata") or {}
    if not meta.get("topup_id") and charge.get("payment_intent"):
        try:
            meta = (await _stripe("GET", f"payment_intents/{charge['payment_intent']}")).get("metadata") or {}
        except ApiError:
            meta = {}
    user = await _user_from(session, meta, charge.get("customer"))
    if user is None:
        log.warning("Refund for charge %s without a known user", charge.get("id"))
        return
    if not (meta.get("topup_id") and meta.get("credits")):
        ended = refunded >= amount and await _end_paid_plan(session, user, charge, newest_only=True)
        spawn(alerts.send_alert("Subscription refund issued",
                                "The plan was refunded in full, so it ended and its unused credits were taken back." if ended else
                                "A subscription charge was refunded. Review that customer's credits in Admin -> Users.",
                                http=registry.http))
        return
    await _take_back_pack(session, user, charge, meta, amount, refunded)


async def _on_dispute(session: AsyncSession, dispute: dict[str, Any]) -> None:
    """The bank already took the money back, so what it paid for ends now. Winning the dispute returns the money:
    then the credits can be given back in Admin -> Users."""
    ended = False
    try:
        charge = await _stripe("GET", f"charges/{dispute.get('charge')}") if dispute.get("charge") else {}
    except ApiError:
        charge = {}
    meta = charge.get("metadata") or {}
    if charge.get("id") and not meta.get("topup_id") and charge.get("payment_intent"):
        try:
            meta = (await _stripe("GET", f"payment_intents/{charge['payment_intent']}")).get("metadata") or {}
        except ApiError:
            pass
    user = await _user_from(session, meta, charge.get("customer")) if charge.get("id") else None
    if user is not None:
        amount = int(charge.get("amount") or 0)
        if meta.get("topup_id") and meta.get("credits"):
            await _take_back_pack(session, user, charge, meta, amount, amount)
            ended = True
        else:
            ended = await _end_paid_plan(session, user, charge)
    spawn(alerts.send_alert("A customer disputed a payment",
                            "Answer it in the Stripe dashboard before its deadline, or the money goes back to them. "
                            + ("What it paid for has ended in Lumisk." if ended else "Check that customer in Admin -> Users."),
                            http=registry.http))


async def _invoice_of(charge: dict[str, Any]) -> dict[str, Any]:
    """The invoice a charge paid. Older Stripe versions name it on the charge, newer ones link it to the payment."""
    invoice = charge.get("invoice")
    if not invoice and charge.get("payment_intent"):
        paid = await _stripe("GET", "invoice_payments?payment[type]=payment_intent"
                                    f"&payment[payment_intent]={charge['payment_intent']}&limit=1")
        invoice = ((paid.get("data") or [{}])[0]).get("invoice")
    if isinstance(invoice, dict):
        invoice = invoice.get("id")
    return await _stripe("GET", f"invoices/{invoice}") if invoice else {}


async def _end_paid_plan(session: AsyncSession, user: User, charge: dict[str, Any], newest_only: bool = False) -> bool:
    """End the plan this charge paid for and take back the credits of it that weren't used. False when no running plan
    belongs to the charge, or (newest_only) when a later month has been paid since."""
    try:
        invoice = await _invoice_of(charge)
    except ApiError:
        return False
    parent = (invoice.get("parent") or {}).get("subscription_details") or {}
    sub_id = invoice.get("subscription") or parent.get("subscription")
    row = await session.scalar(select(Subscription).where(
        Subscription.external_id == sub_id, Subscription.user_id == user.id)) if sub_id else None
    if row is None or row.status in ENDED:
        return False
    keys = [f"invoice:{invoice.get('id')}"] if row.interval != "year" else [f"sub-month:{row.id}:{utcnow():%Y-%m}"]
    given = await session.scalar(select(CreditLedger).where(CreditLedger.user_id == user.id, CreditLedger.idempotency_key.in_(keys)))
    if newest_only and given is not None and row.interval != "year" and await session.scalar(select(CreditLedger.id).where(
            CreditLedger.user_id == user.id, CreditLedger.kind == "subscription", CreditLedger.created_at > given.created_at).limit(1)):
        return False
    try:
        await _stripe("DELETE", f"subscriptions/{row.external_id}")
    except ApiError:
        spawn(alerts.send_alert("A refunded plan needs a look", "Lumisk couldn't cancel a refunded subscription at Stripe. "
                                "Cancel it in the Stripe dashboard, or the customer is charged again.", http=registry.http))
    row.status = "canceled"
    others = await session.scalar(select(Subscription).where(Subscription.user_id == user.id, Subscription.id != row.id,
                                                             Subscription.status.in_(("active", "trialing", "past_due"))).limit(1))
    user.plan_id = others.plan_id if others is not None else "free"
    if given is not None:
        used = -int(await session.scalar(select(func.coalesce(func.sum(CreditLedger.delta), 0)).where(
            CreditLedger.user_id == user.id, CreditLedger.task_id.is_not(None), CreditLedger.created_at >= given.created_at)) or 0)
        take = min(given.delta - max(0, used), await credits.balance_of(session, user.id))
        if take > 0:
            await credits.debit(session, user.id, take, "refund_clawback", idem_key=f"clawback-plan:{charge['id']}", note="Plan refunded")
    observability.security_event("paid_plan_ended", user=user.id, reason="refund" if newest_only else "dispute")
    return True


async def _take_back_pack(session: AsyncSession, user: User, charge: dict[str, Any], meta: dict[str, Any],
                          amount: int, refunded: int) -> None:
    granted = int(meta["credits"])
    target = granted if refunded >= amount else granted * refunded // amount
    taken = await session.scalar(select(func.coalesce(func.sum(CreditLedger.delta), 0)).where(
        CreditLedger.user_id == user.id, CreditLedger.kind == "refund_clawback",
        CreditLedger.idempotency_key.like(f"clawback:{charge['id']}:%")))
    take = min(target + int(taken or 0), await credits.balance_of(session, user.id))
    if take > 0:
        await credits.debit(session, user.id, take, "refund_clawback", idem_key=f"clawback:{charge['id']}:{refunded}",
                            note="Credit pack refunded")


async def _on_invoice_paid(session: AsyncSession, inv: dict[str, Any]) -> None:
    parent = (inv.get("parent") or {}).get("subscription_details") or {}
    sub_id = inv.get("subscription") or parent.get("subscription")
    if not sub_id:
        return  # one-off invoice
    row = await session.scalar(select(Subscription).where(Subscription.external_id == sub_id))
    lines = ((inv.get("lines") or {}).get("data")) or []
    seats = int((lines[0].get("quantity") if lines else 1) or 1)
    if row is None:
        remote = await _stripe("GET", f"subscriptions/{sub_id}")
        meta = remote.get("metadata") or {}
        user = await _user_from(session, meta, inv.get("customer"))
        if user is None:
            raise ApiError(409, "retry_later", "Subscription owner not known yet.")
        row = await upsert_subscription(session, user, sub_id, meta.get("plan_id"), meta.get("interval", "month"), "active")
    user = await _account(session, row.user_id)
    if user is None:
        return
    await session.flush()
    await session.refresh(row)
    ends = [_ts((line.get("period") or {}).get("end")) for line in lines]
    ends = [e for e in ends if e]
    if ends:
        row.current_period_end = max(ends)
    if row.status not in ENDED:
        row.status = "active"
        user.plan_id = row.plan_id
    if inv.get("customer") and not user.stripe_customer_id:
        user.stripe_customer_id = inv["customer"]
    key = f"sub-month:{row.id}:{utcnow():%Y-%m}" if row.interval == "year" else f"invoice:{inv['id']}"
    await grant_month(session, user, row, key, seats)


async def _on_subscription(session: AsyncSession, obj: dict[str, Any], deleted: bool = False) -> None:
    meta = obj.get("metadata") or {}
    row = await session.scalar(select(Subscription).where(Subscription.external_id == obj.get("id")))
    if row is None:
        user = await _user_from(session, meta, obj.get("customer"))
        if user is None:
            return
        row = await upsert_subscription(session, user, obj.get("id"), meta.get("plan_id"), meta.get("interval", "month"),
                                        obj.get("status", "active"))
    user = await _account(session, row.user_id)
    await session.flush()
    await session.refresh(row)  # another message may have changed it while this one waited
    if row.status in ENDED and not deleted:
        return
    row.status = "canceled" if deleted else str(obj.get("status") or row.status)
    row.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
    items = ((obj.get("items") or {}).get("data")) or [{}]
    period_end = _ts(obj.get("current_period_end") or items[0].get("current_period_end"))
    if period_end:
        row.current_period_end = period_end
    if meta.get("plan_id") in PLANS:
        row.plan_id = meta["plan_id"]
    row.currency = str(obj.get("currency") or ((items[0].get("price") or {}).get("currency")) or row.currency or "").lower() or None
    row.seats = int(items[0].get("quantity") or row.seats or 1)
    if user is None:
        return
    if row.status in ("active", "trialing", "past_due"):
        user.plan_id = row.plan_id
    elif row.status in ("canceled", "unpaid", "incomplete_expired"):
        other = await session.scalar(select(Subscription).where(
            Subscription.user_id == user.id, Subscription.id != row.id,
            Subscription.status.in_(("active", "trialing", "past_due"))))
        if other is None:
            user.plan_id = "free"  # credits already paid for stay in the account
