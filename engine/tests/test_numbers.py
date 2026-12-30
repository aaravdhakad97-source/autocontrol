"""What a member sees about their use, and what the owner sees about the business: counted, never guessed."""
from __future__ import annotations

import uuid
from datetime import timedelta

from app import numbers
from app.db import SessionLocal
from app.models import CreditLedger, Subscription, Task, User, utcnow
from app.plans import PLANS
from test_launch import signup, stripe_event


async def _person(session, *, days_ago: float = 1, plan: str = "free", email: str | None = None, **more) -> User:
    user = User(email=email or f"n-{uuid.uuid4().hex[:10]}@example.com", plan_id=plan, credits=more.pop("credits", 40),
                created_at=utcnow() - timedelta(days=days_ago), **more)
    session.add(user)
    await session.flush()
    return user


def _task(user: User, days_ago: float, strategy: str = "single", charged: int = 1, status: str = "done", cost: float = 0.0) -> Task:
    return Task(user_id=user.id, strategy=strategy, status=status, credits_charged=charged, cost_usd=cost,
                started_at=utcnow() - timedelta(days=days_ago))


def test_the_suggested_plan_is_the_smallest_that_fits():
    free, pro = PLANS["free"], PLANS["pro"]
    assert numbers.plan_that_fits(200, free) is None, "300 a month come free"
    assert numbers.plan_that_fits(500, free) == "mini"
    assert numbers.plan_that_fits(900, free) == "starter"
    assert numbers.plan_that_fits(1_500, free) == "pro"
    assert numbers.plan_that_fits(1_500, pro) is None
    assert numbers.plan_that_fits(50_000, pro) == "ultra", "the biggest there is"


async def test_a_member_sees_what_their_credits_made(client):
    user_id = (await signup(client, f"usage-{uuid.uuid4().hex[:8]}@example.com"))["id"]
    empty = (await client.get("/billing/usage")).json()
    assert empty["used"] == 0 and empty["days_left"] is None and empty["fits"] is None
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
        user.credits = 100
        session.add_all([_task(user, 10, "pipeline", 60), _task(user, 9, "website_edit", 10), _task(user, 5, "image", 5),
                         _task(user, 4, "agent", 20), _task(user, 2, charged=3), _task(user, 1, "fusion", 6),
                         _task(user, 1, "agent", 0, status="failed"), _task(user, 40, "pipeline", 500)])
        await session.commit()
    seen = (await client.get("/billing/usage")).json()
    assert seen["made"] == {"websites": 1, "website_changes": 1, "pictures": 1, "jobs": 1, "research": 0, "answers": 2}
    assert seen["used"] == 104, "older than 30 days doesn't count"
    assert seen["need"] == 312 and seen["fits"] == "mini"
    assert seen["days_left"] == 250, "10.4 a day, 10 of them come back free"


async def test_the_business_counts_real_people_and_real_money(client):
    async with SessionLocal() as session:
        before = await numbers.business(session)
        busy = await _person(session)
        once = await _person(session)
        payer = await _person(session, plan="pro")
        yearly = await _person(session, plan="starter", days_ago=90)
        await _person(session, email=f"x{uuid.uuid4().hex[:6]}@demo.test")
        await _person(session, is_admin=True)
        await _person(session, is_guest=True)
        session.add_all([_task(busy, 0.1), _task(busy, 1.2), _task(once, 0.1), _task(once, 0.1, status="failed"),
                         _task(payer, 0.1, charged=30, cost=0.10)])
        session.add_all([
            CreditLedger(user_id=busy.id, delta=-1, balance_after=2, kind="settle_extra"),
            CreditLedger(user_id=once.id, delta=-8, balance_after=0, kind="reserve"),
            CreditLedger(user_id=once.id, delta=500, balance_after=500, kind="topup", idempotency_key=f"dev-topup:{uuid.uuid4().hex}"),
            Subscription(user_id=payer.id, plan_id="pro", currency="inr", seats=1),
            Subscription(user_id=yearly.id, plan_id="starter", currency="usd", interval="year", seats=1, cancel_at_period_end=True,
                         created_at=utcnow() - timedelta(days=80)),
            Subscription(user_id=once.id, plan_id="mini", provider="dev"),
        ])
        await session.commit()
        after = await numbers.business(session)
    grew = {b["id"]: a["people"] - b["people"] for a, b in zip(after["steps"], before["steps"], strict=True)}
    assert grew == {"joined": 3, "first": 3, "back": 1, "low": 1, "paid": 1}
    assert after["income"]["inr"] - before["income"]["inr"] == 149_900
    assert after["income"]["usd"] - before["income"]["usd"] == 400, "a year's price, spread over its months"
    assert after["subscribers"] - before["subscribers"] == 2 and after["started"] - before["started"] == 1
    assert after["ending"] - before["ending"] == 1
    pro = next(p for p in after["plans"] if p["id"] == "pro")
    was = next(p for p in before["plans"] if p["id"] == "pro")
    assert round(pro["cost_usd"] - was["cost_usd"], 4) == 0.10 and pro["price_usd"] == 20.0


async def test_stripe_tells_what_a_plan_is_paid_in(client):
    user = await signup(client, f"money-{uuid.uuid4().hex[:8]}@example.com")
    await stripe_event(client, "customer.subscription.updated", {
        "id": f"sub_{uuid.uuid4().hex[:10]}", "status": "active", "currency": "inr", "customer": f"cus_{uuid.uuid4().hex[:8]}",
        "metadata": {"user_id": user["id"], "plan_id": "team", "interval": "month"}, "items": {"data": [{"quantity": 3}]}})
    async with SessionLocal() as session:
        row = await session.scalar(Subscription.__table__.select().with_only_columns(Subscription.currency).where(Subscription.user_id == user["id"]))
        assert row == "inr"


async def test_only_admins_see_the_business(client):
    await signup(client, f"nosy-{uuid.uuid4().hex[:8]}@example.com")
    assert (await client.get("/admin/business")).status_code == 403
