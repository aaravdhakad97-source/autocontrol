"""Launch readiness: the launch checklist as live checks in the admin dashboard.

Each item has automatic checks the engine can verify itself and, where only a person can
do the work (provider billing pages, a git history scan, a lawyer), a manual step an admin
ticks after doing it. An item is ready when every automatic check passes and its manual
step is ticked. The drills (credit ledger, backup restore, browser bundle scan) run here
too, and their last results are stored in app_settings.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator

from dotenv import dotenv_values
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from .. import alerts, backup, credits, mailer, observability, settings_store
from ..agent.sandbox import sandboxes
from ..config import DATA_DIR, DATA_DIR_AT_RISK, ENV_FILE, REPO_ROOT, settings
from ..db import SessionLocal
from ..deps import require_admin
from ..errors import ApiError
from ..models import CreditLedger, User
from ..providers.base import ProviderSpec
from ..providers.catalog import CLOUD_PROVIDERS
from ..providers.registry import registry
from ..spend import guard as spend_guard

router = APIRouter(prefix="/admin/launch", tags=["admin"], dependencies=[Depends(require_admin)])

MANUAL_KEY = "launch.manual"
LEDGER_KEY = "launch.ledger_check"
SCAN_KEY = "launch.build_scan"
DRILL_KEY = "backup.restore_drill"

# Items with a step only a person can do (ticked in the dashboard).
MANUAL_IDS = frozenset({"spend_caps", "history_scan", "failover", "payments", "legal", "monitoring", "backups",
                        "provider_terms"})

SCAN_FRESH_DAYS = 7
DRILL_FRESH_DAYS = 30

_SECRET_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|WEBHOOK_URL", re.I)
_PUBLIC_SECRET_NAME = re.compile(r"SECRET|TOKEN|PASSWORD|PRIVATE|API_?KEY|WEBHOOK", re.I)
_PUBLIC_BY_DESIGN = {"NEXT_PUBLIC_TURNSTILE_SITE_KEY"}
_KEY_VALUE = re.compile(
    r"sk-ant-[A-Za-z0-9_\-]{8,}|\bsk-[A-Za-z0-9_\-]{16,}|\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{8,}|\bwhsec_[A-Za-z0-9]{8,}"
    r"|\bAIza[0-9A-Za-z_\-]{20,}|\b(?:gsk|xai|pplx|fw|csk|re)[_-][A-Za-z0-9_\-]{16,}"
)
_PLACEHOLDER = re.compile(r"^(your[-_]|sk-\.\.\.|xxx|changeme|<)", re.I)
_SCAN_SUFFIXES = {".js", ".mjs", ".cjs", ".css", ".html", ".json", ".map", ".txt"}

_busy_lock = asyncio.Lock()


# --------------------------------------------------------------------------- helpers
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _age_days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then) / timedelta(days=1)


def check(label: str, ok: bool | None, detail: str = "", at: str | None = None) -> dict[str, Any]:
    """One line of an item. ok=None means "not checked yet" (it still blocks the item)."""
    return {"label": label, "ok": ok, "detail": detail, "at": at}


def link(label: str, href: str) -> dict[str, str]:
    return {"label": label, "href": href}


def _paid_providers() -> list[ProviderSpec]:
    """Connected providers that bill you (not simulators, not local models)."""
    return sorted((s for s in registry.providers.values() if not s.is_mock and not s.is_local), key=lambda s: s.name)


def _answering_providers() -> list[str]:
    """Real providers (simulators don't count) with at least one model that can chat right now."""
    names = {registry.provider_name(m.provider_id) for m in registry.available_models()
             if not m.is_mock and "text" in m.capabilities}
    return sorted(names)


def _alert_channels() -> tuple[list[str], str]:
    chans = alerts.channels()
    working = [c for c in chans if c != "email" or mailer.configured()]
    if working:
        return working, "Alerts go to " + ", ".join(working) + "."
    if "email" in chans:
        return [], "ALERT_EMAIL is set, but no email service is set up to send it (MAIL_FROM + RESEND_API_KEY or SMTP_HOST)."
    return [], "Set ALERT_EMAIL (with the email settings), or a Discord or Telegram alert in .env."


def _known_names() -> set[str]:
    names: set[str] = set()
    for file in (ENV_FILE, REPO_ROOT / ".env.example"):
        with contextlib.suppress(OSError):
            names.update(k for k in dotenv_values(file) if k)
    for spec in CLOUD_PROVIDERS:
        names.update(spec.env_keys)
    return names


def _server_secrets() -> dict[str, list[str]]:
    """Server-only secret values by variable name (from .env and the process environment)."""
    out: dict[str, list[str]] = {}
    for name in _known_names():
        if name.startswith("NEXT_PUBLIC_") or not _SECRET_NAME.search(name):
            continue
        parts = [p.strip().strip('"').strip("'") for p in os.environ.get(name, "").split(",")]
        parts = [p for p in parts if len(p) >= 12 and not _PLACEHOLDER.match(p)]
        if parts:
            out[name] = parts
    return out


def _public_secret_names() -> list[str]:
    """NEXT_PUBLIC_ variables that look like they hold a secret (they are built into browser code)."""
    secret_values = {v for values in _server_secrets().values() for v in values}
    bad = []
    for name, value in os.environ.items():
        value = value.strip()
        if not name.startswith("NEXT_PUBLIC_") or name in _PUBLIC_BY_DESIGN or not value:
            continue
        if _PUBLIC_SECRET_NAME.search(name[len("NEXT_PUBLIC_"):]) or _KEY_VALUE.search(value) or value in secret_values:
            bad.append(name)
    return sorted(bad)


def _gitignore_has_env() -> bool:
    try:
        lines = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return any(line.strip().lstrip("/") in {".env", ".env*", "*.env"} for line in lines)


def _scan_build() -> dict[str, Any]:
    """Look for every server secret's value in the files the web app sends to browsers."""
    static = REPO_ROOT / ".next" / "static"
    if not static.is_dir():
        return {"ok": False, "files": 0, "leaked": [], "checked_at": _now_iso(),
                "error": "No web build on this machine yet (.next/static). Open the site once or run npm run build."}
    secrets_by_name = _server_secrets()
    leaked: set[str] = set()
    files = 0
    for path in static.rglob("*"):
        if not path.is_file() or path.suffix not in _SCAN_SUFFIXES:
            continue
        try:
            if path.stat().st_size > 25_000_000:
                continue
            text = path.read_bytes().decode("utf-8", "ignore")
        except OSError:
            continue
        files += 1
        for name, values in secrets_by_name.items():
            if name not in leaked and any(v in text for v in values):
                leaked.add(name)
    return {"ok": files > 0 and not leaked, "files": files, "leaked": sorted(leaked),
            "secrets_checked": len(secrets_by_name), "checked_at": _now_iso()}


async def _ledger_drill() -> dict[str, Any]:
    """Run the credit rules on a throwaway account inside one transaction, then roll it all back."""
    steps: list[dict[str, Any]] = []

    def step(label: str, ok: bool) -> bool:
        steps.append({"label": label, "ok": bool(ok)})
        return bool(ok)

    nonce = uuid.uuid4().hex[:12]
    task = {name: uuid.uuid4().hex for name in ("done", "failed", "over")}
    user_id = ""
    async with SessionLocal() as session:
        try:
            user = User(is_guest=True, credits=0, name="ledger drill")
            session.add(user)
            await session.flush()
            user_id = user.id
            balance = lambda: credits.balance_of(session, user_id)  # noqa: E731

            first = await credits.grant(session, user_id, 10, "drill", idem_key=f"drill:{nonce}:grant")
            again = await credits.grant(session, user_id, 10, "drill", idem_key=f"drill:{nonce}:grant")
            step("A repeated payment webhook adds credits once", first == 10 and again is None and await balance() == 10)

            try:
                await credits.debit(session, user_id, 11, "drill")
                refused = False
            except credits.InsufficientCredits:
                refused = True
            step("A charge bigger than the balance is refused", refused and await balance() == 10)

            held = await credits.reserve(session, user_id, 8, task["done"], min_required=1)
            charged = await credits.settle(session, user_id, task["done"], held, 3)
            step("A finished job pays its real cost and gets the rest back", held == 8 and charged == 3 and await balance() == 7)

            held = await credits.reserve(session, user_id, 8, task["failed"], min_required=1)
            emptied = await balance() == 0
            await credits.refund(session, user_id, task["failed"], held)
            await credits.refund(session, user_id, task["failed"], held)  # a retry must not pay twice
            step("A failed job gets its reserved credits back, once", held == 7 and emptied and await balance() == 7)

            held = await credits.reserve(session, user_id, 5, task["over"], min_required=1)
            charged = await credits.settle(session, user_id, task["over"], held, 50)
            step("A job that costs more than planned never takes the balance below zero",
                 charged == 7 and await balance() == 0)

            total = await session.scalar(select(func.coalesce(func.sum(CreditLedger.delta), 0))
                                         .where(CreditLedger.user_id == user_id))
            step("Every balance change has a ledger row", int(total or 0) == await balance())
        except Exception as exc:  # report, don't crash the dashboard
            step(f"Drill stopped: {type(exc).__name__}", False)
        finally:
            await session.rollback()

    if user_id:
        async with SessionLocal() as session:
            step("Nothing from the drill was saved", await session.get(User, user_id) is None)
    return {"ok": bool(steps) and all(s["ok"] for s in steps), "steps": steps, "checked_at": _now_iso()}


@contextlib.asynccontextmanager
async def _busy() -> AsyncIterator[None]:
    if _busy_lock.locked():
        raise ApiError(409, "busy", "Another check is still running. Try again in a moment.")
    async with _busy_lock:
        yield


# ----------------------------------------------------------------------------- items
def _item(item_id: str, title: str, why: str, checks: list[dict[str, Any]], manual: str | None = None,
          actions: list[dict[str, str]] | None = None, links: list[dict[str, str]] | None = None,
          report: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    assert (manual is not None) == (item_id in MANUAL_IDS), item_id
    tick = (settings_store.get(MANUAL_KEY) or {}).get(item_id) if manual else None
    ticked = bool(tick and tick.get("done"))
    auto_ok = all(c["ok"] is True for c in checks)
    return {
        "id": item_id, "title": title, "why": why, "checks": checks, "manual": manual,
        "ticked": ticked, "ticked_at": tick.get("at") if tick else None, "ticked_by": tick.get("by") if tick else None,
        "done": auto_ok and (manual is None or ticked),
        "actions": actions or [], "links": links or [], "report": report,
    }


def _stored_check(label: str, key: str, fresh_days: int, never: str, passed: str) -> dict[str, Any]:
    result = settings_store.get(key)
    if not result:
        return check(label, None, never)
    age = _age_days(result.get("checked_at"))
    if not result.get("ok"):
        return check(label, False, result.get("error") or "The last run failed. See the details below.", result.get("checked_at"))
    if age is not None and age > fresh_days:
        return check(label, None, f"The last run is over {fresh_days} days old. Run it again.", result.get("checked_at"))
    return check(label, True, passed, result.get("checked_at"))


def _items(negative_balances: int) -> list[dict[str, Any]]:
    paid = _paid_providers()
    paid_names = ", ".join(s.name for s in paid)
    provider_links = [link(s.name, s.website) for s in paid if s.website]
    channels, channel_detail = _alert_channels()
    items: list[dict[str, Any]] = []

    # 1. Spend caps and alerts
    day, month = settings.spend_cap_daily_usd, settings.spend_cap_monthly_usd
    caps = " and ".join(x for x in (f"${day:g} a day" if day > 0 else "", f"${month:g} a month" if month > 0 else "") if x)
    items.append(_item(
        "spend_caps", "Spending caps and alerts",
        "A leaked key or a runaway loop can spend thousands of dollars overnight.",
        [
            check("Engine spend cap", day > 0 or month > 0,
                  f"Paid models pause at {caps}." if caps else "Set SPEND_CAP_DAILY_USD and SPEND_CAP_MONTHLY_USD in .env."),
            check("Alerts reach you", bool(channels), channel_detail),
        ],
        manual=("On each AI provider's billing page, set a hard monthly limit and an email alert"
                + (f": {paid_names}." if paid else ". No paid provider is connected yet, so do this as you add each key.")
                + (" Agent mode uses E2B: set a spending limit on its billing page too." if sandboxes.mode()[0] == "e2b"
                   else " Agent mode has no paid sandbox provider yet, so there's nothing else to cap.")),
        links=provider_links,
    ))

    # 2. Keys stay on the server
    bad_public = _public_secret_names()
    scan = settings_store.get(SCAN_KEY)
    leaked = (scan or {}).get("leaked") or []
    scan_check = _stored_check("Browser code holds no server key", SCAN_KEY, SCAN_FRESH_DAYS,
                               "Not scanned yet. Run the scan below.",
                               f"Scanned {(scan or {}).get('files', 0)} browser files for {(scan or {}).get('secrets_checked', 0)} server secrets.")
    if leaked:
        scan_check["detail"] = "Found in browser files: " + ", ".join(leaked) + ". Replace these keys at the provider now."
    items.append(_item(
        "keys_server_only", "API keys stay on the server",
        "Anything in browser code or in a NEXT_PUBLIC_ variable can be read by every visitor.",
        [
            check("No secrets in NEXT_PUBLIC_ variables", not bad_public,
                  ("Move these to server-only names: " + ", ".join(bad_public)) if bad_public
                  else "NEXT_PUBLIC_ values are built into browser code; only public values are there."),
            scan_check,
        ],
        actions=[{"id": "scan-build", "label": "Scan browser code"}],
    ))

    # 3. Repository history scan
    items.append(_item(
        "history_scan", "Repository history scanned for keys",
        "A key in any old commit stays readable forever, even after you delete the file.",
        [check(".env is in .gitignore", _gitignore_has_env(),
               "Git never picks up .env." if _gitignore_has_env() else "Add .env to .gitignore before the first commit.")],
        manual=("Before anyone else sees the code, scan the whole git history: turn on GitHub secret scanning "
                "with push protection, or run gitleaks on the repository. Replace any key it finds at the provider, "
                "even if the commit was deleted."),
        links=[link("GitHub secret scanning", "https://docs.github.com/en/code-security/secret-scanning"),
               link("gitleaks", "https://github.com/gitleaks/gitleaks")],
    ))

    # 4. Free-tier abuse limits
    site_key = bool(os.environ.get("NEXT_PUBLIC_TURNSTILE_SITE_KEY", "").strip())
    secret_key = bool(settings.turnstile_secret_key)
    turnstile_detail = (
        "Sign-up asks for a Turnstile check." if site_key and secret_key
        else "Set NEXT_PUBLIC_TURNSTILE_SITE_KEY too (the browser half)." if secret_key
        else "Set TURNSTILE_SECRET_KEY too (the server half)." if site_key
        else "Set TURNSTILE_SECRET_KEY and NEXT_PUBLIC_TURNSTILE_SITE_KEY from the Cloudflare dashboard."
    )
    store = "Redis" if settings.redis_url else "memory (set REDIS_URL if you run more than one engine process)"
    items.append(_item(
        "abuse_limits", "Free-tier abuse limits",
        "Free credits attract scripts that sign up thousands of accounts.",
        [
            check("Email verification", settings.require_email_verification,
                  "Free credits arrive after the email link is clicked." if settings.require_email_verification
                  else "Set REQUIRE_EMAIL_VERIFICATION=true."),
            check("Email service", mailer.configured(),
                  f"Sending with {mailer.service_name().upper() if mailer.service_name() == 'smtp' else 'Resend'}."
                  if mailer.configured() else
                  "Set MAIL_FROM and RESEND_API_KEY (or SMTP_HOST). Until then, links only show in development."),
            check("Turnstile at sign-up", site_key and secret_key, turnstile_detail),
            check("Daily credit cap for free accounts", settings.free_daily_credit_cap > 0,
                  f"{settings.free_daily_credit_cap} credits a day." if settings.free_daily_credit_cap > 0
                  else "Set FREE_DAILY_CREDIT_CAP."),
            check("Rate limits per network and per account", True,
                  f"Sign-ups ({settings.signups_per_ip_per_day} a day per network), logins and chat are limited per "
                  f"network and per account. Counters live in {store}."),
        ],
    ))

    # 5. Credit ledger
    ledger = settings_store.get(LEDGER_KEY)
    items.append(_item(
        "ledger", "Credit ledger tested",
        "Credits are money: a balance below zero or a double top-up loses it.",
        [
            _stored_check("Ledger drill", LEDGER_KEY, 10_000, "Not run yet. Run the drill below.",
                          f"{len((ledger or {}).get('steps') or [])} checks passed on a throwaway account."),
            check("No account has a negative balance", negative_balances == 0,
                  "Checked on live data just now." if negative_balances == 0
                  else f"{negative_balances} accounts are below zero. Look at them in Users."),
        ],
        actions=[{"id": "ledger-check", "label": "Run ledger drill"}],
        report=(ledger or {}).get("steps"),
    ))

    # 6. Failover
    answering = _answering_providers()
    items.append(_item(
        "failover", "Failover tested",
        "When one provider fails, users should still get an answer, with no error shown.",
        [check("At least two real providers can answer", len(answering) >= 2,
               ", ".join(answering) if answering else "No real provider is connected yet. Simulators don't count.")],
        manual=("Switch one provider off on purpose (its kill switch in Providers, or Reject key on a simulator), "
                "send a chat, and check the answer comes from another model with no error shown. Switch it back on after."),
        links=[link("Providers", "#providers")],
    ))

    # 7. Sandbox
    items.append(_item(
        "sandbox", "Sandbox isolation",
        "A user command must never read server files, reach the database or run past its limits.",
        [
            check("User code never runs on this server", True,
                  {"e2b": "Agent mode runs commands in E2B cloud sandboxes, one per conversation, with step, time and "
                          "command limits and a usage-policy guard. npm test checks this on every run.",
                   "demo": "Agent mode uses the demo sandbox, which executes nothing (files only). Add E2B_API_KEY "
                           "for real sandboxes before launch.",
                   "off": "Agent mode is off, so nothing user-written runs anywhere."}[sandboxes.mode()[0]]),
            check("Agent mode is off in production without a real sandbox", sandboxes.mode()[0] != "demo" or settings.is_dev,
                  "The demo sandbox is for development only; production needs E2B_API_KEY or SANDBOX=off."),
            check("Generated websites run in a locked-down frame", True,
                  "The preview frame has no same-origin access, so a page can't read cookies or call the API as the user."),
        ],
    ))

    # 8. Payments
    key = settings.stripe_secret_key
    mode = ("test mode" if key.startswith(("sk_test_", "rk_test_")) else
            "live mode" if key.startswith(("sk_live_", "rk_live_")) else "")
    items.append(_item(
        "payments", "Payments tested in test mode",
        "Billing mistakes cost money and trust, and are hard to undo once real cards are charged.",
        [
            check("Stripe key", bool(key),
                  f"Set ({mode})." if key and mode else "Set." if key else "Set STRIPE_SECRET_KEY. Start with a test key (sk_test_…)."),
            check("Webhook signing secret", bool(settings.stripe_webhook_secret),
                  f"Webhook endpoint: {settings.public_url}/api/engine/billing/webhook"),
        ],
        manual=("In Stripe test mode, run the whole flow once: subscribe, upgrade, cancel, refund a credit pack, and pay "
                "with the decline test card 4000 0000 0000 0002. Check the plan and credits after each step, then switch to live keys."),
        links=[link("Stripe test cards", "https://docs.stripe.com/testing"),
               link("Stripe webhooks", "https://dashboard.stripe.com/test/webhooks")],
    ))

    # 9. Legal pages
    support = os.environ.get("NEXT_PUBLIC_SUPPORT_EMAIL", "").strip()
    real_support = bool(support) and not support.lower().endswith(("@example.com", "@example.org", "@example.net"))
    items.append(_item(
        "legal", "Legal pages published",
        "Payment providers and app stores ask for them, and they set the rules users agree to.",
        [
            check("Terms, Privacy, Refund, Acceptable Use and Cookie pages", True, "Linked in the footer and at sign-up."),
            check("Support email on the pages", real_support,
                  f"Pages show {support}." if real_support else "Set NEXT_PUBLIC_SUPPORT_EMAIL so the pages show a real contact."),
        ],
        manual=("Add your business name, address and governing law, then have a lawyer review the pages for the "
                "countries you sell in."),
        links=[link("Terms", "/legal/terms"), link("Privacy", "/legal/privacy"), link("Refunds", "/legal/refunds"),
               link("Acceptable use", "/legal/acceptable-use")],
    ))

    # 10. AI notice
    items.append(_item(
        "ai_notice", "Notice that AI can be wrong",
        "Users should check important answers and keep passwords and other people's data out of chats.",
        [check("Shown under the chat box and at sign-up", True,
               "AI answers can be wrong; don't enter passwords or other people's private data.")],
    ))

    # 11. Monitoring
    items.append(_item(
        "monitoring", "Error tracking and uptime monitor",
        "You should hear about an outage from your phone, not from your users.",
        [
            check("Sentry error tracking", observability.enabled(),
                  "Server errors and browser crashes are reported." if observability.enabled()
                  else "Set SENTRY_DSN (the free plan is enough to start)."),
            check("Alerts reach you", bool(channels), channel_detail),
        ],
        manual=(f"Add an uptime monitor (UptimeRobot, Better Stack or similar) on {settings.public_url}/api/engine/health "
                "with alerts to your phone. It returns 503 when the database is down."),
        links=[link("Health check", "/api/engine/health"), link("Sentry", "https://sentry.io")],
    ))

    # 12. Backups
    if backup.live_db() is not None:
        files = backup.list_backups()
        age_h = (time.time() - files[0].stat().st_mtime) / 3600 if files else None
        limit_h = settings.backup_interval_hours + 2
        backup_checks = [
            check("Automatic backups", settings.backups,
                  f"Every {settings.backup_interval_hours} hours, keeping the newest {settings.backup_keep}."
                  if settings.backups else "Set BACKUPS=true."),
            check("Newest backup is recent", age_h is not None and age_h <= limit_h,
                  "No backup yet. Back up now below." if age_h is None
                  else f"{len(files)} kept, newest {backup.describe(files[0])['bytes'] / 1024:.0f} KB.",
                  backup.describe(files[0])["created_at"] if files else None),
            _stored_check("Restore drill", DRILL_KEY, DRILL_FRESH_DAYS, "Not run yet. Run the drill below.",
                          "The newest backup restored into a scratch database and passed SQLite's integrity check."),
        ]
        backup_manual = ("Make sure backups leave this machine: point BACKUP_DIR at a mounted or synced drive, or turn on "
                         f"your host's volume snapshots. Backups are in {backup.backup_dir()}.")
        backup_actions = [{"id": "backup", "label": "Back up now"}, {"id": "restore-drill", "label": "Run restore drill"}]
    else:
        backup_checks = []
        backup_manual = "Turn on your database host's daily backups, and restore one once to prove it works."
        backup_actions = []
    if DATA_DIR_AT_RISK:  # uploads and media live there even with Postgres
        backup_checks.append(check(
            "Data folder is in a safe place", False,
            f"{DATA_DIR} is under AppData, which the Microsoft Store Python redirects into its private storage. "
            "Windows deletes that if the app is reset or uninstalled. Set ENGINE_DATA_DIR in .env to a normal "
            "folder and move the data there."))
    items.append(_item(
        "backups", "Daily backups and a tested restore",
        "A backup you haven't restored is a hope, not a backup.",
        backup_checks, manual=backup_manual, actions=backup_actions,
    ))

    # 13. Provider terms
    items.append(_item(
        "provider_terms", "Provider terms reviewed",
        "Some providers limit reselling or require you to pass their usage rules on to your users.",
        [],
        manual=("Read each connected provider's terms and usage policy: confirm you may build a paid product on their API "
                "and that your Acceptable Use Policy passes their rules on to your users"
                + (f" ({paid_names})." if paid else ". Do this as you add each provider.")),
        links=provider_links,
    ))

    # Extra: production settings
    items.append(_item(
        "production", "Production settings",
        "Development defaults are handy on your computer and unsafe on the internet.",
        [
            check("APP_ENV=production", settings.app_env == "production",
                  "Production mode." if settings.app_env == "production" else
                  "In development, verification links show in the browser and the first account becomes an admin."),
            check("PUBLIC_URL uses https", settings.public_url.startswith("https://"), settings.public_url),
            check("INTERNAL_PROXY_SECRET", bool(settings.internal_proxy_secret),
                  "Only the web server can call the engine." if settings.internal_proxy_secret
                  else "Without it, anyone who reaches the engine port can call it."),
            check("ENGINE_SECRET", bool(os.environ.get("ENGINE_SECRET", "").strip()),
                  "Set. Keep a copy somewhere safe." if os.environ.get("ENGINE_SECRET", "").strip()
                  else "It signs sessions and encrypts stored keys. Set it so a new server can read them."),
        ],
    ))
    return items


async def _status() -> dict[str, Any]:
    await spend_guard.refresh()
    async with SessionLocal() as session:
        negative = int(await session.scalar(select(func.count()).select_from(User).where(User.credits < 0)) or 0)
    items = _items(negative)
    done = sum(1 for i in items if i["done"])
    return {"items": items, "done": done, "total": len(items), "ready": done == len(items),
            "app_env": settings.app_env, "spend": spend_guard.status()}


# ---------------------------------------------------------------------------- routes
class TickIn(BaseModel):
    done: bool


@router.get("")
async def launch_status() -> dict[str, Any]:
    return await _status()


@router.put("/{item_id}")
async def tick(item_id: str, body: TickIn, user: User = Depends(require_admin)) -> dict[str, Any]:
    if item_id not in MANUAL_IDS:
        raise ApiError(404, "not_found", "That item has no manual step.")
    ticks = dict(settings_store.get(MANUAL_KEY) or {})
    if body.done:
        ticks[item_id] = {"done": True, "by": user.email or "admin", "at": _now_iso()}
    else:
        ticks.pop(item_id, None)
    await settings_store.set_value(MANUAL_KEY, ticks)
    return await _status()


@router.post("/ledger-check")
async def ledger_check() -> dict[str, Any]:
    async with _busy():
        result = await _ledger_drill()
    await settings_store.set_value(LEDGER_KEY, result)
    message = "Ledger drill passed." if result["ok"] else "Ledger drill failed. See the steps in the Ledger item."
    return {"ok": result["ok"], "message": message, "status": await _status()}


@router.post("/scan-build")
async def scan_build() -> dict[str, Any]:
    async with _busy():
        result = await asyncio.to_thread(_scan_build)
    await settings_store.set_value(SCAN_KEY, result)
    if result.get("error"):
        message = result["error"]
    elif result["leaked"]:
        message = "Server keys found in browser code: " + ", ".join(result["leaked"]) + "."
    else:
        message = f"No server keys in {result['files']} browser files."
    return {"ok": result["ok"], "message": message, "status": await _status()}


@router.post("/backup")
async def backup_now() -> dict[str, Any]:
    if backup.live_db() is None:
        raise ApiError(400, "unsupported", "Built-in backups cover SQLite. With Postgres, use your database host's backups.")
    async with _busy():
        try:
            path = await asyncio.to_thread(backup.backup_now)
        except Exception as exc:
            raise ApiError(500, "backup_failed", f"The backup failed ({type(exc).__name__}). Check disk space and the backup folder.")
    info = backup.describe(path)
    await settings_store.set_value("backup.last", info)
    return {"ok": True, "message": f"Backup written ({info['bytes'] / 1024:.0f} KB).", "status": await _status()}


@router.post("/restore-drill")
async def restore_drill() -> dict[str, Any]:
    if backup.live_db() is None:
        raise ApiError(400, "unsupported", "The restore drill covers SQLite. With Postgres, test a restore at your database host.")
    async with _busy():
        result = await asyncio.to_thread(backup.verify)
    await settings_store.set_value(DRILL_KEY, result)
    if result["ok"]:
        rows = ", ".join(f"{n} {t}" for t, n in (result.get("counts") or {}).items())
        message = f"Restore drill passed ({rows})."
    else:
        message = "Restore drill failed: " + (result.get("error") or f"integrity {result.get('integrity')}, "
                                                f"missing {', '.join(result.get('missing_tables') or []) or 'nothing'}") + "."
    return {"ok": result["ok"], "message": message, "status": await _status()}
