"""SQLite backups and the restore drill.

The engine writes a consistent copy of the live database (SQLite's online backup API, safe
while requests run) every BACKUP_INTERVAL_HOURS and keeps the newest BACKUP_KEEP copies.
The restore drill copies a backup into a scratch database and checks that it opens, passes
SQLite's integrity check and holds the core tables, so you know a backup really restores.

    npm run backup                       back up now
    npm run backup:verify                restore drill on the newest backup
    npm run backup:restore -- <file>     put a backup back (stop the engine first)

Copies live in BACKUP_DIR (default: <data folder>/backups). Point it at a folder that is
copied off this machine, or use your host's volume snapshots, so a lost disk loses nothing.
With Postgres (DATABASE_URL), use your database host's automatic backups instead.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR, settings
from .db import DB_URL, IS_SQLITE

log = logging.getLogger("engine.backup")

CORE_TABLES = ("users", "conversations", "messages", "credit_ledger", "subscriptions")
PREFIX = "engine-"


def backup_dir() -> Path:
    path = Path(settings.backup_dir) if settings.backup_dir else DATA_DIR / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def live_db() -> Path | None:
    return Path(DB_URL.database) if IS_SQLITE and DB_URL.database else None


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _copy(source: Path, target: Path) -> None:
    """Consistent copy through SQLite's backup API (works while the engine is writing)."""
    tmp = target.with_name(target.name + ".part")
    with closing(sqlite3.connect(str(source), timeout=30)) as src, closing(sqlite3.connect(str(tmp))) as dst:
        src.backup(dst)
    tmp.replace(target)


def list_backups() -> list[Path]:
    return sorted(backup_dir().glob(f"{PREFIX}*.db"), reverse=True)


def backup_now() -> Path:
    source = live_db()
    if source is None:
        raise RuntimeError("Built-in backups cover SQLite. With Postgres, turn on your database host's backups.")
    target = backup_dir() / f"{PREFIX}{_stamp()}.db"
    _copy(source, target)
    for old in list_backups()[settings.backup_keep:]:
        old.unlink(missing_ok=True)
    return target


def describe(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {"file": path.name, "bytes": stat.st_size,
            "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()}


def verify(path: Path | None = None) -> dict[str, Any]:
    """Restore drill: restore a backup into a scratch database and check what came back."""
    backups = list_backups()
    path = path or (backups[0] if backups else None)
    if path is None:
        return {"ok": False, "error": "No backup yet. Run a backup first.", "checked_at": datetime.now(timezone.utc).isoformat()}
    scratch = backup_dir() / f"restore-drill-{_stamp()}.db"
    try:
        _copy(path, scratch)
        with closing(sqlite3.connect(str(scratch))) as db:
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            counts = {t: db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in CORE_TABLES if t in tables}
        missing = [t for t in CORE_TABLES if t not in tables]
        ok = integrity == "ok" and not missing
        result: dict[str, Any] = {"ok": ok, "file": path.name, "integrity": integrity, "counts": counts,
                                  "missing_tables": missing}
    except sqlite3.Error as exc:
        result = {"ok": False, "file": path.name, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        scratch.unlink(missing_ok=True)
        scratch.with_name(scratch.name + ".part").unlink(missing_ok=True)
    result["checked_at"] = datetime.now(timezone.utc).isoformat()
    return result


def restore(path: Path) -> Path:
    """Replace the live database with a backup. Stop the engine first. The current database
    is saved next to the backups as before-restore-<time>.db, so a restore can be undone."""
    live = live_db()
    if live is None:
        raise RuntimeError("Restore covers SQLite only.")
    check = verify(path)
    if not check["ok"]:
        raise RuntimeError(f"That backup didn't pass the restore drill: {check}")
    safety = backup_dir() / f"before-restore-{_stamp()}.db"
    if live.exists():
        _copy(live, safety)
    with closing(sqlite3.connect(str(path))) as src, closing(sqlite3.connect(str(live), timeout=30)) as dst:
        src.backup(dst)
    return safety


async def loop() -> None:
    """Background task: a backup whenever the newest one is older than the interval."""
    from . import alerts, settings_store
    from .providers.registry import registry

    if not settings.backups or live_db() is None:
        return
    while True:
        try:
            backups = list_backups()
            age_h = (time.time() - backups[0].stat().st_mtime) / 3600 if backups else float("inf")
            if age_h >= settings.backup_interval_hours:
                path = await asyncio.to_thread(backup_now)
                await settings_store.set_value("backup.last", describe(path))
                log.info("Backup written: %s", path.name)
        except Exception as exc:
            log.error("Backup failed: %s", type(exc).__name__)
            await alerts.send_alert("Backup failed", f"{type(exc).__name__}: {exc}"[:300], http=registry.http)
        await asyncio.sleep(3600)


def _main(argv: list[str]) -> int:
    command = argv[0] if argv else "backup"
    if command == "backup":
        path = backup_now()
        print(f"Backup written: {path}")
    elif command == "list":
        for path in list_backups():
            info = describe(path)
            print(f"{info['created_at']}  {info['bytes'] / 1024:>9.0f} KB  {path.name}")
    elif command == "verify":
        target = Path(argv[1]) if len(argv) > 1 else None
        if target is not None and not target.is_absolute():
            target = backup_dir() / target
        result = verify(target)
        print(("PASS" if result["ok"] else "FAIL") + f"  {result}")
        return 0 if result["ok"] else 1
    elif command == "restore":
        if len(argv) < 2:
            print("Usage: npm run backup:restore -- <backup file name>  (stop the engine first)")
            return 2
        target = Path(argv[1])
        if not target.is_absolute():
            target = backup_dir() / target
        safety = restore(target)
        print(f"Restored {target.name}. The database from before the restore is saved as {safety.name}.")
    else:
        print("Commands: backup | list | verify [file] | restore <file>")
        return 2
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(_main(sys.argv[1:]))
