"""Two honest summaries: what a member got for their credits, and how the business is doing (admins)."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CreditLedger, Subscription, Task, User, utcnow
from .plans import PLANS, Plan, plan_for

DAYS = 30
ENOUGH_DAYS = 3  # with less history than this, a pace would be a guess
LOW_CREDITS = 5


def supply(plan: Plan) -> int:
    """Credits a plan brings in 30 days, when its daily credits are picked up every day."""
    return plan.monthly_credits + plan.daily_credits * DAYS


def plan_that_fits(need: float, current: Plan) -> str | None:
    """The smallest plan that covers `need` credits in 30 days, or None when the current one does."""
    if need <= supply(current):
        return None
    bigger = sorted((p for p in PLANS.values() if not p.per_seat and supply(p) > supply(current)), key=supply)
    if not bigger:
        return None
    return next((p.id for p in bigger if supply(p) >= need), bigger[-1].id)


async def member_summary(session: AsyncSession, user: User) -> dict[str, Any]:
    now = utcnow()
    since = now - timedelta(days=DAYS)
    mine = (Task.user_id == user.id, Task.started_at >= since)
    rows = (await session.execute(select(Task.strategy, func.count(), func.min(Task.started_at)).where(
        *mine, Task.status == "done").group_by(Task.strategy))).all()
    used = int(await session.scalar(select(func.coalesce(func.sum(Task.credits_charged), 0)).where(*mine)) or 0)
    count = {strategy: int(n) for strategy, n, _ in rows}
    made = {"websites": count.pop("pipeline", 0), "website_changes": count.pop("website_edit", 0), "pictures": count.pop("image", 0),
            "jobs": count.pop("agent", 0), "research": count.pop("research", 0), "answers": sum(count.values())}
    days = (now - min(first for *_, first in rows)).total_seconds() / 86_400 if rows else 0.0
    plan = plan_for(user.plan_id, user.is_guest)
    left = need = None
    if days >= ENOUGH_DAYS and used > 0:
        pace = used / days
        need = round(pace * DAYS)
        net = pace - plan.daily_credits
        left = min(365, int(user.credits / net)) if net > 0 else None
    return {"days": DAYS, "used": used, "made": made, "days_left": left, "need": need,
            "fits": plan_that_fits(need, plan) if need else None}


async def business(session: AsyncSession, days: int = DAYS) -> dict[str, Any]:
    """Real accounts only: no guests, no demo accounts, no admins. Payments only through Stripe."""
    now = utcnow()
    since = now - timedelta(days=days)
    real = (User.is_guest.is_(False), User.is_admin.is_(False), or_(User.email.is_(None), User.email.notlike("%@demo.test")))
    new = select(User.id).where(*real, User.created_at >= since)

    work = select(Task.user_id, func.count(func.distinct(func.date(Task.started_at))).label("days")).where(
        Task.user_id.in_(new), Task.status == "done").group_by(Task.user_id).subquery()
    first, back = (await session.execute(select(func.count(), func.coalesce(func.sum(case((work.c.days >= 2, 1), else_=0)), 0))
                                         .select_from(work))).one()
    # Holding credits for a running request dips the balance for a moment; that isn't running low.
    low = await session.scalar(select(func.count(func.distinct(CreditLedger.user_id))).where(
        CreditLedger.user_id.in_(new), CreditLedger.kind != "reserve", CreditLedger.balance_after < LOW_CREDITS))
    paid = await session.scalar(select(func.count()).select_from(User).where(User.id.in_(new), or_(
        User.id.in_(select(Subscription.user_id).where(Subscription.provider == "stripe", Subscription.status.notlike("incomplete%"))),
        User.id.in_(select(CreditLedger.user_id).where(CreditLedger.kind == "topup", CreditLedger.idempotency_key.like("topup:%"))))))
    joined = await session.scalar(select(func.count()).select_from(new.subquery()))

    subs = list((await session.scalars(select(Subscription).join(User, User.id == Subscription.user_id).where(
        *real, Subscription.provider == "stripe"))).all())
    active = [s for s in subs if s.status in ("active", "past_due") and s.plan_id in PLANS]
    income, unknown = {"inr": 0, "usd": 0}, 0
    for s in active:
        if s.currency not in income:  # saved before the currency was kept: shown, not guessed
            unknown += 1
            continue
        price = PLANS[s.plan_id].price(s.currency, s.interval) * max(1, s.seats or 1)
        income[s.currency] += round(price / 12) if s.interval == "year" else price

    spent = {row[0]: row[1:] for row in (await session.execute(
        select(User.plan_id, func.count(func.distinct(Task.user_id)), func.count(), func.coalesce(func.sum(Task.cost_usd), 0.0),
               func.coalesce(func.sum(Task.credits_charged), 0))
        .join(User, User.id == Task.user_id).where(*real, Task.started_at >= since).group_by(User.plan_id))).all()}
    members = dict((await session.execute(select(User.plan_id, func.count()).where(*real).group_by(User.plan_id))).all())
    plans = []
    for p in PLANS.values():
        people, requests, cost, credits = spent.get(p.id, (0, 0, 0.0, 0))
        plans.append({"id": p.id, "name": p.name, "members": int(members.get(p.id, 0)), "active": int(people), "requests": int(requests),
                      "cost_usd": round(float(cost), 4), "cost_per_person_usd": round(float(cost) / people, 4) if people else None,
                      "price_usd": p.price_month / 100, "credits": int(credits)})
    return {
        "days": days,
        "steps": [
            {"id": "joined", "label": "Signed up", "people": int(joined or 0)},
            {"id": "first", "label": "Got a first result", "people": int(first)},
            {"id": "back", "label": "Came back another day", "people": int(back)},
            {"id": "low", "label": f"Ran low (under {LOW_CREDITS} credits)", "people": int(low or 0)},
            {"id": "paid", "label": "Paid", "people": int(paid or 0)},
        ],
        "income": income, "income_unknown": unknown, "subscribers": len(active),
        "started": sum(1 for s in subs if s.created_at >= since),
        "ended": sum(1 for s in subs if s.status in ("canceled", "unpaid", "incomplete_expired") and s.updated_at >= since),
        "ending": sum(1 for s in active if s.cancel_at_period_end),
        "late": sum(1 for s in active if s.status == "past_due"),
        "plans": plans,
    }
