"""Many people at once: nobody holds a database connection while waiting, and there is a fair line when it's full."""
from __future__ import annotations

import asyncio
import uuid

import pytest

from app.db import engine as db_engine
from app.engine import line as line_module
from app.engine.line import Line, TooBusy

from test_projects_signin import parse_sse


async def _join(client) -> None:
    r = await client.post("/auth/signup", json={"email": f"many-{uuid.uuid4().hex[:8]}@example.com",
                                                "password": "correct horse battery", "accept_terms": True})
    assert r.status_code == 200, r.text


async def test_waiting_computers_hold_no_database_connections(client):
    await _join(client)
    code = (await client.post("/devices/pair-code")).json()["code"]
    token = (await client.post("/devices/pair", json={"code": code, "name": "Laptop"})).json()["token"]
    before = db_engine.pool.checkedout()
    polls = [asyncio.create_task(client.get("/devices/link/poll?wait=3", headers={"x-device-token": token})) for _ in range(12)]
    held = 99
    while held > 0 and not any(p.done() for p in polls):  # a slow computer needs a moment to get them all waiting
        await asyncio.sleep(0.05)
        held = db_engine.pool.checkedout() - before
    assert all(r.status_code == 200 for r in await asyncio.gather(*polls))
    assert held <= 0, f"{held} connections were held by computers that only wait"


async def test_paid_plans_go_first_and_nobody_waits_forever(override, monkeypatch):
    override("max_jobs", 1)
    queue, came = Line(), []
    await queue.enter(0)

    async def one(name: str, priority: int) -> None:
        await queue.enter(priority)
        came.append(name)
        queue.leave()

    jobs = [asyncio.create_task(one("free", 0))]
    await asyncio.sleep(0)
    jobs.append(asyncio.create_task(one("pro", 1)))
    await asyncio.sleep(0.01)
    queue.leave()
    await asyncio.gather(*jobs)
    assert came == ["pro", "free"] and queue.working == 0 and queue.waiting == []

    monkeypatch.setattr(line_module, "PATIENCE_S", 0.02)  # after a while, waiting counts more than the plan
    came.clear()
    await queue.enter(0)
    jobs = [asyncio.create_task(one("free", 0))]
    await asyncio.sleep(0.1)
    jobs.append(asyncio.create_task(one("ultra", 2)))
    await asyncio.sleep(0.01)
    queue.leave()
    await asyncio.gather(*jobs)
    assert came == ["free", "ultra"]


async def test_stopping_or_giving_up_in_the_line_leaves_no_gap(override, monkeypatch):
    override("max_jobs", 1)
    queue = Line()
    await queue.enter(0)
    stopped = asyncio.create_task(queue.enter(0))
    await asyncio.sleep(0.01)
    stopped.cancel()
    with pytest.raises(asyncio.CancelledError):
        await stopped
    monkeypatch.setattr(line_module, "MAX_WAIT_S", 0.05)
    with pytest.raises(TooBusy):
        await queue.enter(2)
    async with queue.resting():  # waiting for Allow / Deny: somebody else works meanwhile
        assert await asyncio.wait_for(queue.enter(0), 1) == 0.0
        queue.leave()
    queue.leave()
    assert queue.working == 0 and queue.waiting == []


async def test_a_full_engine_says_so_and_then_answers(client, override):
    await _join(client)
    override("max_jobs", 1)
    await line_module.line.enter(0)
    asking = asyncio.create_task(client.post("/chat", json={"message": "What is a leap year?"}))
    await asyncio.sleep(0.5)
    line_module.line.leave()
    r = await asking
    steps = [d.get("text", "") for name, d in parse_sse(r.text) if name == "thinking"]
    assert any("busy right now" in s for s in steps), steps[:4]
    assert any(name == "done" for name, _ in parse_sse(r.text))
    assert line_module.line.working == 0


async def test_a_line_that_never_moves_costs_nothing(client, override, monkeypatch):
    await _join(client)
    before = (await client.get("/auth/me")).json()["user"]["credits"]
    override("max_jobs", 1)
    monkeypatch.setattr(line_module, "MAX_WAIT_S", 0.1)
    await line_module.line.enter(0)
    r = await client.post("/chat", json={"message": "What is a leap year?"})
    line_module.line.leave()
    error = next(d for name, d in parse_sse(r.text) if name == "error")
    assert error["code"] == "busy" and "weren't charged" in error["message"]
    assert (await client.get("/auth/me")).json()["user"]["credits"] == before
