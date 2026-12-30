"""FastAPI entry point.

Run (from engine/):  .venv\\Scripts\\python -m uvicorn app.main:app --port 8000
The Next.js app proxies /api/engine/* here; the engine itself listens on 127.0.0.1 only.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.types import ASGIApp, Receive, Scope, Send

from . import backup, mailer, observability, routines as routine_runner, settings_store, web
from .config import DATA_DIR, DATA_DIR_AT_RISK, settings
from .db import IS_SQLITE, READY_KEY, Base, SessionLocal, init_db, one_at_a_time, ready_for
from .db import engine as db_engine
from .engine import pipeline
from .errors import ApiError
from .models import ModelRow, PlanRow, ProviderRow
from .plans import PLANS
from .providers.catalog import CLOUD_PROVIDERS, MOCK_PROVIDERS
from .providers.registry import registry
from .ratelimit import limiter
from .routes import (
    addons, admin, agent, auth, billing, chat, conversations, devices, engine_info, files, launch, media, plugins, projects,
    routines, signin, telemetry, voice,
)
from .spend import guard as spend_guard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("engine")


async def seed_reference_data() -> None:
    """Mirror plans, catalog providers and models into the database (for reporting and joins)."""
    async with SessionLocal() as session:
        await one_at_a_time(session)
        for plan in PLANS.values():
            await session.merge(PlanRow(id=plan.id, name=plan.name, price_month_cents=plan.price_month,
                                        price_year_cents=plan.price_year, monthly_credits=plan.monthly_credits,
                                        meta=plan.public()))
        for spec in [*CLOUD_PROVIDERS, *MOCK_PROVIDERS]:
            await session.merge(ProviderRow(id=spec.id, name=spec.name, kind=spec.kind, base_url=spec.base_url,
                                            meta={"aggregator": spec.aggregator, "simulated": spec.is_mock}))
            for model in spec.models:
                await session.merge(ModelRow(id=model.id, provider_id=spec.id, api_name=model.api_name,
                                             display_name=model.display_name, tier=model.tier,
                                             meta={"price_in": model.price_in, "price_out": model.price_out}))
        await session.commit()


def _setup_version() -> str:
    """Changes whenever the tables, plans or catalog do."""
    tables = [f"{t.name}.{c.name}:{c.type!r}" for t in Base.metadata.sorted_tables for c in t.columns]
    plans = [(p.id, p.name, p.price_month, p.price_year, p.monthly_credits, p.public()) for p in PLANS.values()]
    # Only what is stored, in a fixed order: a set prints differently in every process.
    catalog = [(s.id, s.name, s.kind, s.base_url, s.aggregator, s.is_mock,
                [(m.id, m.api_name, m.display_name, m.tier, m.price_in, m.price_out) for m in s.models])
               for s in [*CLOUD_PROVIDERS, *MOCK_PROVIDERS]]
    return hashlib.sha256(json.dumps((tables, plans, catalog), default=str).encode()).hexdigest()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    observability.init()
    if settings.hosted and IS_SQLITE:
        raise RuntimeError("DATABASE_URL must be set for a hosted Lumisk: its own disk is emptied all the time.")
    version = _setup_version()
    is_set_up = await ready_for(version)
    if not is_set_up:
        await init_db()
    await settings_store.load_all()
    await limiter.init()
    if not is_set_up:
        await seed_reference_data()
        if not IS_SQLITE:
            await settings_store.set_value(READY_KEY, version)
    try:
        if closed := await pipeline.close_interrupted():
            log.info("Closed %d request(s) that were cut off when the engine last stopped", closed)
    except Exception:  # tidying up must never keep the engine from starting
        log.exception("Could not close interrupted requests")
    await registry.start()
    await asyncio.to_thread(web.certificates)  # takes most of a second: not in the middle of someone's question
    await spend_guard.refresh(force=True)
    health_task = asyncio.create_task(registry.health_loop())
    backup_task = asyncio.create_task(backup.loop())
    cleanup_task = asyncio.create_task(conversations.temporary_chats_loop())
    routine_task = asyncio.create_task(routine_runner.loop())
    mode = "SIMULATORS (no cloud keys yet)" if registry.mock_mode else "live providers"
    log.info("%s engine ready: %d models from %d providers, %s", settings.brand_name,
             len(registry.available_models()), len(registry.providers), mode)
    log.info("Data folder: %s", DATA_DIR)
    if DATA_DIR_AT_RISK:
        log.warning("The data folder is under AppData, which the Microsoft Store Python redirects into its "
                    "private storage: resetting or uninstalling that app deletes it, backups included. Set "
                    "ENGINE_DATA_DIR in .env to a normal folder and move the data there (see README).")
    if not settings.is_dev:
        _warn_about_production_gaps()
    try:
        yield
    finally:
        health_task.cancel()
        backup_task.cancel()
        cleanup_task.cancel()
        routine_task.cancel()
        for task, _owner in list(pipeline.RUNNING.values()):
            task.cancel()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.gather(health_task, backup_task, cleanup_task, routine_task, return_exceptions=True), timeout=5)
        await registry.close()
        await db_engine.dispose()


class InternalSecretMiddleware:
    """Only our own Next.js proxy may call the engine (when INTERNAL_PROXY_SECRET is set)."""

    OPEN_PATHS = ("/health",)

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        secret = settings.internal_proxy_secret
        if scope["type"] == "http" and secret:
            path = scope.get("path", "")
            docs = settings.is_dev and (path.startswith("/docs") or path == "/openapi.json")
            if path not in self.OPEN_PATHS and not docs:
                provided = ""
                for name, value in scope.get("headers", []):
                    if name == b"x-internal-secret":
                        provided = value.decode("latin-1")
                        break
                if not hmac.compare_digest(provided.encode(), secret.encode()):
                    response = JSONResponse(status_code=403, content={
                        "error": {"code": "forbidden", "message": "Direct access to the engine is not allowed."}})
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


app = FastAPI(
    title=f"{settings.brand_name} Engine",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.is_dev else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.is_dev else None,
)
app.add_middleware(InternalSecretMiddleware)


@app.exception_handler(ApiError)
async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    headers = {"Retry-After": str(exc.extra["retry_after"])} if exc.status == 429 and "retry_after" in exc.extra else None
    return JSONResponse(status_code=exc.status, content=exc.payload(), headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    first: dict[str, Any] = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
    return JSONResponse(status_code=422, content={"error": {"code": "invalid_request",
                                                            "message": f"Invalid {field}: {first.get('msg', 'bad value')}"}})


@app.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    log.error("Unhandled error: %s", type(exc).__name__, exc_info=exc)
    observability.capture_exception(exc)
    return JSONResponse(status_code=500, content={"error": {"code": "internal", "message": "Something went wrong on our side."}})


@app.get("/health")
async def health_check() -> JSONResponse:
    """For uptime monitors (open without the proxy secret). 503 when the database is unreachable."""
    db_ok = True
    try:
        async with SessionLocal() as session:
            await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=5)
    except Exception:
        db_ok = False
    body: dict[str, Any] = {"ok": db_ok, "database": "ok" if db_ok else "unreachable",
                            "providers": len(registry.providers), "models": len(registry.available_models()),
                            "mock_mode": registry.mock_mode}
    return JSONResponse(status_code=200 if db_ok else 503, content=body)


def _warn_about_production_gaps() -> None:
    """Loud log lines for launch blockers that are plain configuration."""
    gaps = []
    if not settings.internal_proxy_secret:
        gaps.append("INTERNAL_PROXY_SECRET is empty (anyone who can reach the engine port can call it)")
    if settings.require_email_verification and not mailer.configured():
        gaps.append("no email service: verification links can't be sent (set MAIL_FROM + RESEND_API_KEY or SMTP_HOST)")
    if not settings.stripe_secret_key:
        gaps.append("STRIPE_SECRET_KEY is empty: checkout is off")
    if settings.spend_cap_daily_usd <= 0 and settings.spend_cap_monthly_usd <= 0:
        gaps.append("no SPEND_CAP_DAILY_USD / SPEND_CAP_MONTHLY_USD")
    for gap in gaps:
        log.warning("Launch check: %s", gap)


for module in (auth, signin, chat, conversations, projects, engine_info, files, plugins, voice, billing, admin, launch, media,
               telemetry, agent, addons, devices, routines):
    app.include_router(module.router)
