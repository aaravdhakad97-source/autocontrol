"""Admin launch checklist: access, manual ticks, ledger drill, backup + restore drill, build scan."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select, update

from app.db import SessionLocal
from app.models import CreditLedger, User
from app.routes import launch

PASSWORD = "correct horse battery"
ITEMS = {"spend_caps", "keys_server_only", "history_scan", "abuse_limits", "ledger", "failover", "sandbox",
         "payments", "legal", "ai_notice", "monitoring", "backups", "provider_terms", "production"}


async def signup(client, email: str, admin: bool) -> dict:
    r = await client.post("/auth/signup", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    async with SessionLocal() as session:
        await session.execute(update(User).where(User.id == user["id"]).values(is_admin=admin))
        await session.commit()
    return user


def item(status: dict, item_id: str) -> dict:
    return next(i for i in status["items"] if i["id"] == item_id)


def line(entry: dict, label: str) -> dict:
    return next(c for c in entry["checks"] if c["label"] == label)


async def counts() -> tuple[int, int]:
    async with SessionLocal() as session:
        users = await session.scalar(select(func.count()).select_from(User))
        rows = await session.scalar(select(func.count()).select_from(CreditLedger))
    return int(users or 0), int(rows or 0)


async def test_checklist_is_admins_only_and_lists_every_item(client):
    await signup(client, "launch-member@example.com", admin=False)
    assert (await client.get("/admin/launch")).status_code == 403
    assert (await client.post("/admin/launch/ledger-check")).status_code == 403

    await signup(client, "launch-admin@example.com", admin=True)
    status = (await client.get("/admin/launch")).json()
    assert {i["id"] for i in status["items"]} == ITEMS and status["total"] == len(ITEMS)
    assert status["ready"] is False and 0 <= status["done"] < status["total"]
    # Simulators don't count as real providers, so the failover item can't pass in tests.
    assert line(item(status, "failover"), "At least two real providers can answer")["ok"] is False
    # A development setup is never ready for the internet.
    assert item(status, "production")["done"] is False


async def test_manual_ticks_persist(client):
    await signup(client, "launch-ticks@example.com", admin=True)
    r = await client.put("/admin/launch/provider_terms", json={"done": True})
    assert r.status_code == 200
    terms = item(r.json(), "provider_terms")
    assert terms["ticked"] is True and terms["done"] is True and terms["ticked_by"] == "launch-ticks@example.com"

    # Items without a manual step can't be ticked; unknown ids neither.
    assert (await client.put("/admin/launch/sandbox", json={"done": True})).status_code == 404
    assert (await client.put("/admin/launch/nope", json={"done": True})).status_code == 404

    # A tick alone doesn't make an item ready while its automatic checks fail.
    r = await client.put("/admin/launch/failover", json={"done": True})
    assert item(r.json(), "failover")["ticked"] is True and item(r.json(), "failover")["done"] is False

    r = await client.put("/admin/launch/provider_terms", json={"done": False})
    assert item(r.json(), "provider_terms")["ticked"] is False
    await client.put("/admin/launch/failover", json={"done": False})


async def test_ledger_drill_passes_and_leaves_nothing_behind(client):
    await signup(client, "launch-ledger@example.com", admin=True)
    before = await counts()
    r = await client.post("/admin/launch/ledger-check")
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True, body
    ledger = item(body["status"], "ledger")
    assert all(step["ok"] for step in ledger["report"]) and len(ledger["report"]) >= 7
    assert line(ledger, "Ledger drill")["ok"] is True
    assert line(ledger, "No account has a negative balance")["ok"] is True
    assert ledger["done"] is True
    assert await counts() == before  # the throwaway account and its rows were rolled back


async def test_backup_and_restore_drill_from_the_dashboard(client, override, tmp_path: Path):
    override("backup_dir", str(tmp_path / "backups"))
    await signup(client, "launch-backup@example.com", admin=True)

    status = (await client.get("/admin/launch")).json()
    assert line(item(status, "backups"), "Restore drill")["ok"] in (None, True)

    r = await client.post("/admin/launch/backup")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert line(item(r.json()["status"], "backups"), "Newest backup is recent")["ok"] is True

    r = await client.post("/admin/launch/restore-drill")
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True, body
    assert "users" in body["message"]
    assert line(item(body["status"], "backups"), "Restore drill")["ok"] is True


async def test_data_folder_in_store_python_storage_is_flagged(client, monkeypatch):
    await signup(client, "launch-datadir@example.com", admin=True)
    status = (await client.get("/admin/launch")).json()
    labels = {c["label"] for c in item(status, "backups")["checks"]}
    assert "Data folder is in a safe place" not in labels  # the test data folder is in Temp, which is fine

    monkeypatch.setattr(launch, "DATA_DIR_AT_RISK", True)
    status = (await client.get("/admin/launch")).json()
    flag = line(item(status, "backups"), "Data folder is in a safe place")
    assert flag["ok"] is False and "ENGINE_DATA_DIR" in flag["detail"]


async def test_build_scan_finds_server_keys_in_browser_code(client, monkeypatch, tmp_path: Path):
    await signup(client, "launch-scan@example.com", admin=True)
    fake = "sk_" + "test_" + "launchscan0123456789"  # assembled so the repo secret scan skips this file
    monkeypatch.setattr(launch, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(launch, "_known_names", lambda: {"FAKE_SERVICE_API_KEY"})
    monkeypatch.setenv("FAKE_SERVICE_API_KEY", fake)

    r = await client.post("/admin/launch/scan-build")
    assert r.json()["ok"] is False and "No web build" in r.json()["message"]

    chunks = tmp_path / ".next" / "static" / "chunks"
    chunks.mkdir(parents=True)
    (chunks / "app.js").write_text('console.log("hello")', encoding="utf-8")
    r = await client.post("/admin/launch/scan-build")
    assert r.json()["ok"] is True
    assert line(item(r.json()["status"], "keys_server_only"), "Browser code holds no server key")["ok"] is True

    (chunks / "leak.js").write_text(f'const k="{fake}";', encoding="utf-8")
    r = await client.post("/admin/launch/scan-build")
    body = r.json()
    assert body["ok"] is False and "FAKE_SERVICE_API_KEY" in body["message"]
    assert fake not in r.text  # names only, never the value
    scan = line(item(body["status"], "keys_server_only"), "Browser code holds no server key")
    assert scan["ok"] is False and "FAKE_SERVICE_API_KEY" in scan["detail"]


async def test_secret_looking_public_variables_are_flagged(client, monkeypatch):
    await signup(client, "launch-public@example.com", admin=True)
    monkeypatch.setenv("NEXT_PUBLIC_TURNSTILE_SITE_KEY", "0x4AAAAAAA-public-by-design")
    status = (await client.get("/admin/launch")).json()
    assert line(item(status, "keys_server_only"), "No secrets in NEXT_PUBLIC_ variables")["ok"] is True

    monkeypatch.setenv("NEXT_PUBLIC_OPENAI_API_KEY", "anything-at-all-123")
    status = (await client.get("/admin/launch")).json()
    check = line(item(status, "keys_server_only"), "No secrets in NEXT_PUBLIC_ variables")
    assert check["ok"] is False and "NEXT_PUBLIC_OPENAI_API_KEY" in check["detail"]
