"""Lumisk online (Vercel): files in the database, Stop across engines, no work past the host's limit."""
from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app import filestore, link_relay, uploads, verification
from app.db import Base, SessionLocal, postgres
from app.devices_hub import Hub
from app.engine import pipeline
from app.models import Device, LinkJob, RateHit, StoredFile, Task, User
from app.ratelimit import RateLimiter

ENGINE = Path(__file__).resolve().parents[1]


async def _member(client) -> str:
    r = await client.post("/auth/signup", json={"email": f"online-{uuid.uuid4().hex[:8]}@example.com",
                                                "password": "correct horse battery", "accept_terms": True})
    assert r.status_code == 200, r.text
    return r.json()["user"]["id"]


def test_a_database_address_from_a_host_works_as_it_is():
    url, args = postgres("postgres://me:p%40ss@db-pooler.example.com/lumisk?sslmode=require&channel_binding=require")
    assert url.drivername == "postgresql+asyncpg" and url.password == "p@ss" and url.host == "db-pooler.example.com"
    assert not url.query and args["ssl"].check_hostname
    assert args["statement_cache_size"] == 0 and args["prepared_statement_name_func"]() != args["prepared_statement_name_func"]()
    assert "ssl" not in postgres("postgresql://me@localhost/lumisk")[1]


def test_every_table_can_be_made_in_postgres_without_length_limits():
    for table in Base.metadata.sorted_tables:
        sql = str(CreateTable(table).compile(dialect=postgresql.dialect()))
        assert "VARCHAR(" not in sql
    assert "BYTEA" in str(CreateTable(StoredFile.__table__).compile(dialect=postgresql.dialect()))


async def test_uploads_and_pictures_are_kept_in_the_database(client, override):
    override("hosted", True)
    client.base_url = "https://testserver"  # online, the sign-in cookie only travels over https
    user_id = await _member(client)
    r = await client.post("/files", files={"file": ("notes.txt", b"hello online", "text/plain")})
    assert r.status_code == 200, r.text
    file_id = r.json()["file"]["id"]
    assert not uploads.stored_path(user_id, file_id, ".txt").exists()
    assert (await client.get(f"/files/{file_id}/content")).content == b"hello online"
    assert (await client.get("/files")).json()["limits"]["file_bytes"] == 4 * uploads.MB
    assert (await client.delete(f"/files/{file_id}")).status_code == 200
    async with SessionLocal() as session:
        assert (await session.scalars(select(StoredFile).where(StoredFile.user_id == user_id))).all() == []

    name = f"{uuid.uuid4().hex}.png"
    await filestore.save(filestore.MEDIA, name, b"\x89PNG" + b"x" * 600_000, owner=user_id)
    shown = await client.get(f"/media/{name}")
    assert shown.status_code == 200 and len(shown.content) == 600_004 and "private" in shown.headers["cache-control"]
    assert (await client.get(f"/media/{uuid.uuid4().hex}.png")).status_code == 404


async def test_stop_reaches_a_job_in_another_engine(client, override, monkeypatch):
    override("hosted", True)
    client.base_url = "https://testserver"
    monkeypatch.setattr(pipeline, "STOP_LOOK_S", 0.05)
    user_id = await _member(client)
    task_id = uuid.uuid4().hex
    async with SessionLocal() as session:
        session.add(Task(id=task_id, user_id=user_id, status="running"))
        await session.commit()
    job = asyncio.create_task(asyncio.sleep(30))  # "the other engine": this one's RUNNING doesn't know the job
    watch = asyncio.create_task(pipeline._watch_for_stop(task_id, job))
    assert await pipeline.ask_to_stop(task_id, "someone-else") is False
    assert (await client.post(f"/chat/stop/{task_id}")).json() == {"stopped": True}
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(job, 5)
    await watch
    async with SessionLocal() as session:
        await session.delete(await session.get(User, user_id))
        await session.commit()


async def test_scheduled_tasks_say_they_need_the_computer(client, override):
    await _member(client)
    body = {"prompt": "Tell me the news", "every": "day", "at": "09:00", "tz": "UTC"}
    override("hosted", True)
    r = await client.post("/routines", json=body)
    assert r.status_code == 409 and "on your computer" in r.json()["error"]["message"]


async def test_limits_are_shared_by_every_engine(client, override):
    override("hosted", True)
    key = f"login:email:{uuid.uuid4().hex}@example.com"
    assert [(await RateLimiter().hit(key, 2, 60))[0] for _ in range(3)] == [True, True, False]  # three engines, one count
    allowed, wait = await RateLimiter().hit(key, 2, 60)
    assert not allowed and 1 <= wait <= 61
    async with SessionLocal() as session:
        row = await session.get(RateHit, hashlib.sha256(key.encode()).hexdigest())
        row.expires_at = time.time() - 1
        await session.commit()
    assert (await RateLimiter().hit(key, 2, 60))[0]  # a new window


async def test_an_admin_address_nobody_checked_is_no_admin(client, override):
    email = f"boss-{uuid.uuid4().hex[:8]}@example.com"
    override("admin_emails", (email,))
    override("app_env", "production")
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery", "accept_terms": True})
    assert r.status_code == 200, r.text
    async with SessionLocal() as session:
        user = await session.scalar(select(User).where(User.email == email))
        assert user.is_admin is False
        await verification.welcome(session, user)  # the emailed link, or Google, proved it
        assert user.is_admin is True


async def test_a_computer_works_online_when_every_request_lands_on_another_engine(client, override, monkeypatch):
    """The chat, the computer and the Allow press each get an engine of their own: only the database joins them."""
    override("hosted", True)
    client.base_url = "https://testserver"
    for name in ("RESULT_LOOK_S", "JOB_LOOK_S", "ANSWER_LOOK_S"):
        monkeypatch.setattr(link_relay, name, 0.02)
    user_id = await _member(client)
    code = (await client.post("/devices/pair-code")).json()["code"]
    assert (await client.post("/devices/pair", json={"code": "WRONG-CODE", "name": "x"})).status_code == 400
    paired = (await client.post("/devices/pair", json={"code": code, "name": "Shop laptop", "report": {
        "folders": ["C:/Users/a"], "abilities": {"files": True, "terminal": True, "control": True}}})).json()
    assert (await client.post("/devices/pair", json={"code": code, "name": "x"})).status_code == 400, "a code works once"
    link, device = {"x-device-token": paired["token"]}, paired["device_id"]
    assert (await client.get("/devices/link/poll?wait=0", headers=link)).json() == {"job": None}

    chat = Hub()  # the engine that answers the chat has never heard of this computer
    assert chat.online(user_id) == []
    await chat.sync(user_id)
    assert [d.name for d in chat.online(user_id)] == ["Shop laptop"] and chat.online(user_id)[0].abilities["control"]

    async def computer():
        job = (await client.get("/devices/link/poll?wait=5", headers=link)).json()["job"]
        async with SessionLocal() as session:
            stored = (await session.scalars(select(LinkJob).where(LinkJob.device_id == device))).one()
            assert "private-name" not in stored.job, "what a job says is unreadable in the database"
        r = await client.post("/devices/link/result", headers=link, json={"job_id": job["id"], "ok": True, "output": f"did {job['action']}"})
        assert r.json() == {"ok": True}
        again = await client.post("/devices/link/result", headers=link, json={"job_id": job["id"], "ok": True, "output": "again"})
        assert again.json() == {"ok": False}

    working = asyncio.create_task(computer())
    done = await chat.run(device, "read", {"path": "private-name.txt"}, timeout=8)
    await working
    assert done["ok"] and done["output"] == "did read"
    async with SessionLocal() as session:
        assert (await session.scalars(select(LinkJob).where(LinkJob.device_id == device))).all() == [], "nothing stays behind"

    question = await chat.ask(user_id, "chat-1", device, "run")
    waiting = asyncio.create_task(chat.wait_approval(question, timeout=5))
    assert (await client.post(f"/devices/approvals/{question}", json={"allow": True, "for_chat": True})).json() == {"ok": True}
    assert await waiting == "allow" and chat.pre_approved("chat-1", device, "run")
    assert (await client.post(f"/devices/approvals/{question}", json={"allow": True})).status_code == 404
    other = Hub()
    await other.sync(user_id)
    assert other.pre_approved("chat-1", device, "run") and not other.pre_approved("chat-2", device, "run")
    late = await chat.ask(user_id, "chat-1", device, "delete")
    assert await chat.wait_approval(late, timeout=0.05) == "timeout"
    assert (await client.post(f"/devices/approvals/{late}", json={"allow": True})).status_code == 404, "too late counts for nothing"

    # Somebody else can neither see nor answer for it, and a removed computer stops at once.
    mine = await chat.ask(user_id, "chat-1", device, "run")
    await _member(client)
    assert (await client.post(f"/devices/approvals/{mine}", json={"allow": True})).status_code == 404
    assert (await client.get("/devices")).json()["devices"] == []
    async with SessionLocal() as session:
        await session.delete(await session.get(Device, device))
        await session.commit()
    assert (await chat.run(device, "list", {}, timeout=1))["ok"] is False
    await chat.sync(user_id)
    assert chat.online(user_id) == []


async def test_the_limit_on_parallel_requests_counts_every_engine(client, override):
    override("hosted", True)
    client.base_url = "https://testserver"
    user_id = await _member(client)
    async with SessionLocal() as session:
        session.add_all([Task(user_id=user_id, status="running"), Task(user_id=user_id, status="running")])
        await session.commit()
    r = await client.post("/chat", json={"message": "hello"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_jobs"


def _start(**extra: str) -> subprocess.CompletedProcess[str]:
    code = ("import asyncio\nfrom app.config import settings, DATA_DIR\nfrom app.main import app, _setup_version\n"
            "print(settings.public_url, settings.max_run_s, settings.routines, _setup_version())\n"
            "async def go():\n    async with app.router.lifespan_context(app): pass\nasyncio.run(go())\n")
    env = {**os.environ, "DATABASE_URL": "", "VERCEL": "1", "PUBLIC_URL": "", "ROUTINES": "", "VERCEL_URL": "lumisk-test.vercel.app", **extra}
    return subprocess.run([sys.executable, "-c", code], cwd=ENGINE, env=env, capture_output=True, text=True, timeout=60)


def test_a_hosted_engine_refuses_to_start_without_a_lasting_database_and_secret(tmp_path):
    # .env on this computer has a secret, so an empty one is passed on purpose.
    starts = [{"PYTHONHASHSEED": "1"}, {"PYTHONHASHSEED": "2"}, {"ENGINE_SECRET": ""}]
    with ThreadPoolExecutor(3) as pool:
        first, second, no_secret = pool.map(lambda e: _start(ENGINE_DATA_DIR=str(tmp_path / str(len(str(e)))), **e), starts)
    assert first.returncode and "DATABASE_URL must be set" in first.stderr
    url, limit, scheduled, version = first.stdout.split()
    assert (url, limit) == ("https://lumisk-test.vercel.app", "270")
    assert version == second.stdout.split()[3]  # the same in every process, or each start would set everything up again
    assert "ENGINE_SECRET must be set" in no_secret.stderr
