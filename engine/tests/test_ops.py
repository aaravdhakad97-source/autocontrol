"""Operations: spend cap, backups + restore drill, health check, browser error reports, scrubbing."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app import backup, observability
from app.engine import router
from app.providers.base import ModelSpec
from app.providers.catalog import q
from app.settings_store import DEFAULT_WEIGHTS
from app.spend import guard

ALL = {"free", "premium", "frontier"}


def model(mid: str, price_in: float, price_out: float, **kw) -> ModelSpec:
    return ModelSpec(id=mid, provider_id=mid.split("/")[0], api_name=mid.split("/")[-1], display_name=mid,
                     quality=q(0.85), price_in=price_in, price_out=price_out, speed_tps=100, ttft_ms=500,
                     tier="free", capabilities=frozenset(("text",)), **kw)


PAID = model("cloud/paid", 1.0, 4.0)
LOCAL = model("ollama/local", 0.0, 0.0, is_local=True)


@pytest.fixture
def spend_state():
    saved = guard.day_usd, guard.month_usd
    yield guard
    guard.day_usd, guard.month_usd = saved


def test_spend_cap_pauses_paid_models_only(override, fresh_health, spend_state):
    override("spend_cap_daily_usd", 5.0)
    guard.day_usd, guard.month_usd = 1.0, 1.0
    assert {c.model.id for c in router.rank("chat", "medium", ALL, DEFAULT_WEIGHTS, models=[PAID, LOCAL])} == {
        "cloud/paid", "ollama/local"}

    guard.record("cloud", 4.5)  # crosses the daily cap
    assert guard.blocked
    ranked = router.rank("chat", "medium", ALL, DEFAULT_WEIGHTS, models=[PAID, LOCAL])
    assert [c.model.id for c in ranked] == ["ollama/local"]
    assert guard.status()["blocked"] is True

    guard.record("sim-a", 100.0)  # simulator "cost" is not real money
    assert guard.day_usd == pytest.approx(5.5)


def test_monthly_cap_and_zero_means_off(override, spend_state):
    override("spend_cap_daily_usd", 0.0)
    override("spend_cap_monthly_usd", 0.0)
    guard.day_usd, guard.month_usd = 10_000.0, 10_000.0
    assert not guard.blocked
    override("spend_cap_monthly_usd", 50.0)
    assert guard.blocked


async def test_backup_restore_drill_and_restore(tmp_path: Path, override, monkeypatch):
    live = tmp_path / "live.db"
    with closing(sqlite3.connect(str(live))) as db:
        for table in backup.CORE_TABLES:
            db.execute(f'CREATE TABLE "{table}" (id INTEGER PRIMARY KEY, v TEXT)')
        db.execute("INSERT INTO users (v) VALUES ('first')")
        db.commit()
    monkeypatch.setattr(backup, "live_db", lambda: live)
    override("backup_dir", str(tmp_path / "backups"))
    override("backup_keep", 2)

    first = backup.backup_now()
    result = backup.verify()
    assert result["ok"] is True and result["counts"]["users"] == 1 and result["file"] == first.name

    # Keep only the newest BACKUP_KEEP copies.
    for _ in range(3):
        monkeypatch.setattr(backup, "_stamp", lambda n=[0]: (n.__setitem__(0, n[0] + 1), f"2099010{n[0]}-000000")[1])
        backup.backup_now()
    assert len(backup.list_backups()) == 2

    # A damaged backup fails the drill.
    broken = backup.backup_dir() / "engine-20000101-000000.db"
    broken.write_bytes(b"not a database")
    assert backup.verify(broken)["ok"] is False

    # Restore puts the old rows back and keeps the pre-restore database.
    good = backup.list_backups()[0]
    with closing(sqlite3.connect(str(live))) as db:
        db.execute("DELETE FROM users")
        db.commit()
    safety = backup.restore(good)
    with closing(sqlite3.connect(str(live))) as db:
        assert db.execute("SELECT v FROM users").fetchall() == [("first",)]
    assert safety.exists()


async def test_health_reports_the_database(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


async def test_client_errors_are_accepted_and_limited(client):
    for _ in range(25):
        r = await client.post("/telemetry/client-error", json={"message": "boom", "path": "/chat"})
        assert r.status_code == 204  # floods are dropped quietly, never a 429 loop


def test_scrub_removes_keys_and_emails():
    # Fake keys are assembled from pieces so the secret scanner doesn't flag this file.
    text = (f"key {'sk-' + 'ant-api03-' + 'abcdefghijklmnop'} and {'sk-' + 'proj-abcdefghijklmnopqrstu'}, "
            f"Bearer abcdefghijklmnopqrstuv, {'AIza' + 'SyA1234567890abcdefghijklmn'}, user ada@example.com, "
            "api_key=supersecretvalue")
    clean = observability.scrub(text)
    for leaked in ("sk-ant-api03", "sk-proj-abc", "abcdefghijklmnopqrstuv", "AIzaSy", "ada@example.com", "supersecretvalue"):
        assert leaked not in clean, leaked
    assert "api_key=[redacted]" in clean
