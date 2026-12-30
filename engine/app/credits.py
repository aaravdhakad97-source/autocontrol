"""Credit ledger.

Rules:
* Every grant and spend writes one credit_ledger row in the same transaction as the
  balance change on users.credits.
* Balance updates are a single conditional UPDATE, so the balance can never go
  negative even with concurrent requests.
* Each operation carries an idempotency key; replaying it (webhook retry, double
  click, crash recovery) is a no-op.
* Jobs reserve credits up front, then settle to the real cost (refund or small
  extra charge capped at the balance) or refund fully on failure.

Callers own the transaction: call these inside a session and commit afterwards.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from datetime import time as dtime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .models import CreditLedger, Task, User
from .plans import Plan


class InsufficientCredits(Exception):
    def __init__(self, balance: int = 0, needed: int = 0):
        super().__init__("insufficient credits")
        self.balance = balance
        self.needed = needed


async def balance_of(session: AsyncSession, user_id: str) -> int:
    value = await session.scalar(select(User.credits).where(User.id == user_id))
    return int(value or 0)


async def _apply(
    session: AsyncSession,
    user_id: str,
    delta: int,
    kind: str,
    *,
    idem_key: str | None = None,
    task_id: str | None = None,
    note: str | None = None,
    require_balance: bool = False,
) -> int | None:
    """Apply one balance change + ledger row. Returns the new balance, or None when
    the idempotency key was already used. Raises InsufficientCredits when a debit
    would take the balance below zero."""
    if idem_key:
        seen = await session.scalar(select(CreditLedger.id).where(CreditLedger.idempotency_key == idem_key))
        if seen:
            return None

    stmt = update(User).where(User.id == user_id)
    if delta < 0 and require_balance:
        stmt = stmt.where(User.credits >= -delta)
    stmt = stmt.values(credits=User.credits + delta).returning(User.credits).execution_options(synchronize_session=False)
    new_balance = (await session.execute(stmt)).scalar_one_or_none()
    if new_balance is None:
        raise InsufficientCredits(await balance_of(session, user_id), -delta)

    session.add(
        CreditLedger(
            user_id=user_id,
            delta=delta,
            balance_after=int(new_balance),
            kind=kind,
            idempotency_key=idem_key,
            task_id=task_id,
            note=(note or "")[:300] or None,
        )
    )
    # Flush now: a duplicate idempotency key (race) raises IntegrityError here and
    # the caller's rollback also undoes the balance UPDATE above.
    await session.flush()
    return int(new_balance)


async def grant(
    session: AsyncSession, user_id: str, amount: int, kind: str, *, idem_key: str | None = None, note: str | None = None
) -> int | None:
    if amount <= 0:
        return None
    return await _apply(session, user_id, amount, kind, idem_key=idem_key, note=note)


async def debit(session: AsyncSession, user_id: str, amount: int, kind: str, *, idem_key: str | None = None, note: str | None = None) -> int | None:
    if amount <= 0:
        return None
    return await _apply(session, user_id, -amount, kind, idem_key=idem_key, note=note, require_balance=True)


async def reserve(session: AsyncSession, user_id: str, amount: int, task_id: str, min_required: int) -> int:
    """Hold up to `amount` credits for a job. Needs at least `min_required`.
    Returns the amount actually held."""
    balance = await balance_of(session, user_id)
    if balance < max(1, min_required):
        raise InsufficientCredits(balance, min_required)
    hold = min(amount, balance)
    await _apply(session, user_id, -hold, "reserve", idem_key=f"reserve:{task_id}", task_id=task_id, require_balance=True)
    return hold


async def settle(session: AsyncSession, user_id: str, task_id: str, reserved: int, actual: int) -> int:
    """Settle a reservation to the real cost. Returns the credits actually charged."""
    actual = max(0, actual)
    if actual <= reserved:
        refund_amount = reserved - actual
        if refund_amount:
            await _apply(session, user_id, refund_amount, "settle_refund", idem_key=f"settle:{task_id}", task_id=task_id)
        return actual
    extra = actual - reserved
    take = min(extra, await balance_of(session, user_id))
    if take > 0:
        await _apply(session, user_id, -take, "settle_extra", idem_key=f"settle:{task_id}", task_id=task_id, require_balance=True)
    return reserved + take


async def refund(session: AsyncSession, user_id: str, task_id: str, reserved: int) -> None:
    if reserved > 0:
        await _apply(session, user_id, reserved, "refund", idem_key=f"refund:{task_id}", task_id=task_id)


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


async def spent_today(session: AsyncSession, user_id: str) -> int:
    """Credits used since midnight UTC: charged by finished jobs plus held by running ones."""
    start = datetime.combine(utc_today(), dtime.min)
    charged = await session.scalar(select(func.coalesce(func.sum(Task.credits_charged), 0)).where(
        Task.user_id == user_id, Task.started_at >= start, Task.status != "running"))
    held = await session.scalar(select(func.coalesce(func.sum(Task.credits_reserved), 0)).where(
        Task.user_id == user_id, Task.started_at >= start, Task.status == "running"))
    return int(charged or 0) + int(held or 0)


async def daily_grant(session: AsyncSession, user: User, plan: Plan) -> int | None:
    """Free plan gets a daily top-up (+ streak tracking) on first use each day.
    Accounts that haven't confirmed their email yet get nothing until they do."""
    if user.is_guest or not plan.daily_credits:
        return None
    if settings.require_email_verification and user.email_verified_at is None:
        return None
    today = utc_today()
    if user.last_daily_grant == today:
        return None
    yesterday = date.fromordinal(today.toordinal() - 1)
    user.streak_days = (user.streak_days or 0) + 1 if user.last_daily_grant == yesterday else 1
    user.last_daily_grant = today
    return await grant(session, user.id, plan.daily_credits, "daily", idem_key=f"daily:{user.id}:{today.isoformat()}")
