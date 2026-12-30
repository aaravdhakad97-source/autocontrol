"""Credit ledger: idempotency, no negative balances, reserve -> settle/refund, daily grants."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app import credits
from app.db import SessionLocal
from app.models import CreditLedger, User
from app.plans import PLANS, credits_for


async def _user(balance: int = 0) -> str:
    async with SessionLocal() as session:
        user = User(email=None, credits=0)
        session.add(user)
        await session.flush()
        if balance:
            await credits.grant(session, user.id, balance, "test", idem_key=f"seed:{user.id}")
        await session.commit()
        return user.id


async def _balance(user_id: str) -> int:
    async with SessionLocal() as session:
        return await credits.balance_of(session, user_id)


async def test_grant_is_idempotent(db):
    uid = await _user()
    for _ in range(3):
        async with SessionLocal() as session:
            await credits.grant(session, uid, 25, "topup", idem_key="topup:abc-" + uid)
            await session.commit()
    assert await _balance(uid) == 25
    async with SessionLocal() as session:
        rows = await session.scalar(select(func.count()).select_from(CreditLedger).where(CreditLedger.user_id == uid))
    assert rows == 1


async def test_debit_never_goes_negative(db):
    uid = await _user(10)
    async with SessionLocal() as session:
        with pytest.raises(credits.InsufficientCredits):
            await credits.debit(session, uid, 11, "spend")
        await session.rollback()
    assert await _balance(uid) == 10


async def test_reserve_then_settle_refunds_the_difference(db):
    uid = await _user(100)
    async with SessionLocal() as session:
        held = await credits.reserve(session, uid, 30, "task-1-" + uid, min_required=2)
        await session.commit()
    assert held == 30 and await _balance(uid) == 70
    async with SessionLocal() as session:
        charged = await credits.settle(session, uid, "task-1-" + uid, held, 4)
        await session.commit()
    assert charged == 4 and await _balance(uid) == 96
    async with SessionLocal() as session:  # settling twice is a no-op
        await credits.settle(session, uid, "task-1-" + uid, held, 4)
        await session.commit()
    assert await _balance(uid) == 96


async def test_settle_extra_is_capped_at_balance(db):
    uid = await _user(12)
    async with SessionLocal() as session:
        held = await credits.reserve(session, uid, 10, "task-2-" + uid, min_required=1)
        charged = await credits.settle(session, uid, "task-2-" + uid, held, 50)
        await session.commit()
    assert charged == 12 and await _balance(uid) == 0


async def test_refund_on_failure(db):
    uid = await _user(40)
    async with SessionLocal() as session:
        held = await credits.reserve(session, uid, 24, "task-3-" + uid, min_required=6)
        await credits.refund(session, uid, "task-3-" + uid, held)
        await credits.refund(session, uid, "task-3-" + uid, held)  # idempotent
        await session.commit()
    assert await _balance(uid) == 40


async def test_reserve_requires_the_minimum(db):
    uid = await _user(5)
    async with SessionLocal() as session:
        with pytest.raises(credits.InsufficientCredits) as info:
            await credits.reserve(session, uid, 60, "task-4-" + uid, min_required=20)
    assert info.value.balance == 5 and info.value.needed == 20


async def test_concurrent_reservations_cannot_overspend(db):
    uid = await _user(10)

    async def attempt(i: int) -> int:
        async with SessionLocal() as session:
            try:
                held = await credits.reserve(session, uid, 4, f"race-{i}-{uid}", min_required=4)
                await session.commit()
                return held
            except credits.InsufficientCredits:
                await session.rollback()
                return 0

    held = await asyncio.gather(*(attempt(i) for i in range(6)))
    balance = await _balance(uid)
    assert balance >= 0
    assert sum(held) + balance == 10
    assert sum(held) <= 10


async def test_daily_grant_once_per_day_with_streak(db):
    uid = await _user()
    plan = PLANS["free"]
    async with SessionLocal() as session:
        user = await session.get(User, uid)
        user.last_daily_grant = date.today() - timedelta(days=1)
        user.streak_days = 3
        assert await credits.daily_grant(session, user, plan) == plan.daily_credits
        assert await credits.daily_grant(session, user, plan) is None  # same day: nothing more
        await session.commit()
        assert user.streak_days == 4


def test_pricing_has_margin_and_floors():
    assert credits_for(0.0, "chat", "single") == 1
    assert credits_for(0.0, "website_build", "pipeline") == 20
    assert credits_for(0.10, "chat", "single") == 30  # $0.10 real cost -> 3x margin at $0.01/credit
    assert credits_for(0.0, "chat", "fusion") == 6
    # an edit to a generated site is priced as an edit (pricing page: "Website edit from 8"),
    # not as another full build, and real cost still wins when it's higher
    assert credits_for(0.0, "website_build", "website_edit") == 8
    assert credits_for(0.10, "website_build", "website_edit") == 30
