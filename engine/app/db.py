"""Async SQLAlchemy setup. SQLite by default, Postgres via DATABASE_URL."""
from __future__ import annotations

import logging
import ssl
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from sqlalchemy import Connection, String, event, inspect, literal, select, text, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapper

from .config import DATA_DIR, HOSTED, env

log = logging.getLogger("engine.db")


class Base(DeclarativeBase):
    pass


@compiles(String, "postgresql")
def _any_length(_type: String, _compiler: Any, **_kw: Any) -> str:
    """SQLite never enforced the lengths in models.py; Postgres would refuse a text one letter too long."""
    return "VARCHAR"


def postgres(raw: str) -> tuple[URL, dict[str, Any]]:
    """The address a database host hands out (postgres://…?sslmode=require), as the asyncpg driver wants it."""
    url = make_url(raw)
    query = dict(url.query)
    secure = query.pop("sslmode", "") in ("require", "verify-ca", "verify-full")
    query.pop("channel_binding", None)
    # Hosts put a pooler in front that hands every query to another connection: nothing may be remembered between them.
    args: dict[str, Any] = {"statement_cache_size": 0, "prepared_statement_cache_size": 0,
                            "prepared_statement_name_func": lambda: f"__lumisk_{uuid4()}__", "timeout": 20}
    if secure:
        args["ssl"] = ssl.create_default_context()
    return url.set(drivername="postgresql+asyncpg", query=query), args


def _database_url() -> URL:
    raw = env("DATABASE_URL")
    if raw.startswith("postgres"):
        return postgres(raw)[0]
    if raw:
        return make_url(raw)
    # URL.create avoids parsing problems with spaces/brackets in Windows paths.
    return URL.create("sqlite+aiosqlite", database=str(DATA_DIR / "engine.db"))


DB_URL = _database_url()
IS_SQLITE = DB_URL.get_backend_name() == "sqlite"


def _engine_options() -> dict[str, Any]:
    if IS_SQLITE:
        return {"connect_args": {"timeout": 30}}
    options: dict[str, Any] = {"pool_pre_ping": True, "pool_recycle": 240}
    if DB_URL.get_backend_name() == "postgresql":
        options["connect_args"] = postgres(env("DATABASE_URL"))[1]
    if HOSTED:  # several engines share the database's connections
        options |= {"pool_size": 3, "max_overflow": 7}
    return options


engine = create_async_engine(DB_URL, **_engine_options())

if IS_SQLITE:

    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record) -> None:  # pragma: no cover - driver glue
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


@event.listens_for(Mapper, "before_insert")
@event.listens_for(Mapper, "before_update")
def _no_nul(_mapper: Any, _connection: Any, target: Any) -> None:
    """Postgres can't store the zero character, which text taken out of a PDF sometimes has."""
    if not IS_SQLITE:
        for name, value in list(vars(target).items()):
            if isinstance(value, str) and "\x00" in value:
                setattr(target, name, value.replace("\x00", ""))


SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


def add_missing_columns(sync_conn: Connection) -> list[str]:
    """create_all() creates missing tables but never changes existing ones. Add each column a
    model has and its table lacks, so an upgrade needs no manual migration. New columns must be
    nullable or have a plain default. Returns "table.column" for every column added."""
    inspector = inspect(sync_conn)
    quote = sync_conn.dialect.identifier_preparer.quote
    added: list[str] = []
    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        present = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present or column.primary_key:
                continue
            ddl = (f"ALTER TABLE {quote(table.name)} ADD COLUMN {quote(column.name)} "
                   f"{column.type.compile(dialect=sync_conn.dialect)}")
            default = column.default
            if default is not None and getattr(default, "is_scalar", False):
                rendered = literal(default.arg, column.type).compile(
                    dialect=sync_conn.dialect, compile_kwargs={"literal_binds": True})
                ddl += f" DEFAULT {rendered}"
                if not column.nullable:
                    ddl += " NOT NULL"
            sync_conn.exec_driver_sql(ddl)
            added.append(f"{table.name}.{column.name}")
    return added


READY_KEY = "boot.ready"  # app_settings: which version of the tables and catalog this database was set up for


async def one_at_a_time(conn: Any) -> None:
    """Engines starting at the same moment take turns to set up a shared database (until their commit)."""
    if DB_URL.get_backend_name() == "postgresql":
        await conn.execute(text("SELECT pg_advisory_xact_lock(7272741)"))


async def ready_for(version: str) -> bool:
    """Has another start already set this database up? Checking everything again takes seconds over a network."""
    from .models import AppSetting

    if IS_SQLITE:
        return False
    try:
        async with SessionLocal() as session:
            return await session.scalar(select(AppSetting.value).where(AppSetting.key == READY_KEY)) == version
    except DBAPIError:  # a new, empty database
        return False


async def init_db() -> None:
    from . import models  # registers tables on Base.metadata

    async with engine.begin() as conn:
        await one_at_a_time(conn)
        await conn.run_sync(Base.metadata.create_all)
        added = await conn.run_sync(add_missing_columns)
        if "users.email_verified_at" in added:
            # Accounts made before email verification existed keep working: count them as confirmed.
            users = models.User.__table__
            await conn.execute(update(users).where(users.c.is_guest.is_(False)).values(email_verified_at=users.c.created_at))
    if added:
        log.info("Database upgraded: added %s", ", ".join(added))
