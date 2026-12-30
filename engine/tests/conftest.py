"""Test setup: isolated data dir, simulators only, no real keys, fast simulated models.

Environment variables are set *before* the app is imported (config reads them once).
"""
from __future__ import annotations

import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="engine-test-")
os.environ.update({
    "ENGINE_DATA_DIR": _TMP,
    "ENGINE_SECRET": "test-secret-" + "x" * 40,
    "INTERNAL_PROXY_SECRET": "",
    "APP_ENV": "development",
    "PUBLIC_URL": "http://localhost:3000",
    "LUMISK_ONLY_HERE": "1",  # as scripts/dev.mjs and fast.mjs start it
    "MOCK_PROVIDERS": "on",
    "MOCK_FAILURE_RATE": "0",
    "MOCK_SPEED": "40",
    "OLLAMA": "off",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", ""),  # an empty Postgres, to run the tests on that instead
    "REDIS_URL": "",
    "STRIPE_SECRET_KEY": "",
    "STRIPE_WEBHOOK_SECRET": "whsec_test",
    "ADMIN_EMAILS": "",
    "MODERATION": "basic",
    "GUEST_TRIAL_MESSAGES": "3",
    "GUESTS_PER_IP_PER_DAY": "50",
    # Most tests sign up and chat straight away; test_verification switches these on.
    "REQUIRE_EMAIL_VERIFICATION": "false",
    "FREE_DAILY_CREDIT_CAP": "0",
    "SIGNUPS_PER_IP_PER_DAY": "1000",
    "TURNSTILE_SECRET_KEY": "",
    "MAIL_FROM": "",
    "RESEND_API_KEY": "",
    "SMTP_HOST": "",
    "ALERT_EMAIL": "",
    "BACKUPS": "off",
    "ROUTINES": "off",
    "SENTRY_DSN": "",
    "SPEND_CAP_DAILY_USD": "0",
    "SPEND_CAP_MONTHLY_USD": "0",
    # Plugins: never call a real search API from tests, and start with every plugin allowed.
    "TAVILY_API_KEY": "",
    "BRAVE_SEARCH_API_KEY": "",
    "SERPER_API_KEY": "",
    "PLUGINS_DISABLED": "",
    "HEDGE_AFTER_SECONDS": "6",
})

from app.providers.catalog import CLOUD_PROVIDERS  # noqa: E402

for _spec in CLOUD_PROVIDERS:  # never touch a real provider from tests
    for _name in _spec.env_keys:
        os.environ[_name] = ""

# The engine re-reads .env when the file changes (new keys work without a restart). Tests must never
# pick up the developer's real keys, even when .env is edited while they run: point those readers at an
# empty file. (Editing .env during a run once sent tests to real, paid providers.)
from pathlib import Path  # noqa: E402

import app.agent.sandbox as _sandbox_module  # noqa: E402
import app.providers.registry as _registry_module  # noqa: E402

_NO_ENV_FILE = Path(tempfile.mkdtemp(prefix="lumisk-tests-")) / ".env"
_registry_module.ENV_FILE = _NO_ENV_FILE
_sandbox_module.ENV_FILE = _NO_ENV_FILE

import app.routes.signin as _signin_module  # noqa: E402

_signin_module.ENV_FILE = _NO_ENV_FILE  # Google keys
os.environ["E2B_API_KEY"] = ""
os.environ["SITE_PHOTOS"] = "off"  # no real photo searches from tests

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.providers.health import health  # noqa: E402


def pytest_collection_modifyitems(items):
    """The first account ever made becomes the admin, so the test about that goes before any other test signs up."""
    items.sort(key=lambda item: item.name != "test_signup_chat_charges_credits")  # the rest keep their order


@pytest.fixture(scope="session")
async def app():
    from app.main import app as fastapi_app

    async with fastapi_app.router.lifespan_context(fastapi_app):
        yield fastapi_app


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=60) as c:
        yield c


@pytest.fixture(scope="session")
async def db():
    from app.db import init_db

    await init_db()
    yield


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Each test starts with empty rate-limit windows (the limiter itself is exercised in test_api)."""
    from app.ratelimit import limiter

    limiter._hits.clear()
    yield


@pytest.fixture(autouse=True)
def no_real_link(monkeypatch, tmp_path):
    """Tests never start the real Lumisk Link (it would open an Allow / Deny window on this screen), and never see
    this computer's real Link settings. The fixture's list records the calls instead ("start" for a restart)."""
    from app import local_link

    started: list[tuple] = []
    monkeypatch.setenv("LUMISK_LINK_DIR", str(tmp_path / "lumisk-link"))
    monkeypatch.setattr(local_link, "start_link",
                        lambda code, server, name, asked_by: started.append((code, server, name, asked_by)))
    monkeypatch.setattr(local_link, "resume_link", lambda: started.append(("start",)))
    yield started


@pytest.fixture
def override():
    """override("name", value) changes one setting for this test only (Settings is frozen)."""
    from app.config import settings

    saved: dict[str, object] = {}

    def set_value(name: str, value: object) -> None:
        saved.setdefault(name, getattr(settings, name))
        object.__setattr__(settings, name, value)

    yield set_value
    for name, value in saved.items():
        object.__setattr__(settings, name, value)


@pytest.fixture
def fresh_health():
    """Reset circuit breakers / stats so tests don't leak state into each other."""
    health.providers.clear()
    health.models.clear()
    health.killed.clear()
    yield health
    health.providers.clear()
    health.models.clear()
    health.killed.clear()
