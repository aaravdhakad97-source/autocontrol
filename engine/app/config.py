"""Engine configuration.

Everything is read from the single `.env` file at the repository root (shared with the
Next.js app), so pasting a provider key there is all it takes to switch a provider on.
The engine re-reads that file every few seconds (see providers/registry.py).
"""
from __future__ import annotations

import logging
import os
import secrets
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ENGINE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ENGINE_DIR.parent
ENV_FILE = REPO_ROOT / ".env"

load_dotenv(ENV_FILE, override=False)

log = logging.getLogger("engine.config")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_bool(name: str, default: bool = False) -> bool:
    raw = env(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(env(name) or default)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(env(name) or default)
    except ValueError:
        return default


def env_list(name: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in env(name).split(",") if part.strip())


# Running online on Vercel: no lasting disk, several engines at once, and each one sleeps between requests.
HOSTED = env_bool("LUMISK_HOSTED") or bool(env("VERCEL"))


def _public_url() -> str:
    host = env("VERCEL_BRANCH_URL") or env("VERCEL_URL")
    return (env("PUBLIC_URL") or (f"https://{host}" if host else "http://localhost:3000")).rstrip("/")


def is_store_python() -> bool:
    """True on the Microsoft Store build of Python. Windows quietly redirects what it writes
    under AppData into that app's private storage, which is deleted if the app is reset or removed."""
    return os.name == "nt" and "PythonSoftwareFoundation.Python" in sys.base_prefix


def _inside(child: Path, parent: Path) -> bool:
    c = os.path.normcase(os.path.abspath(child))
    p = os.path.normcase(os.path.abspath(parent)).rstrip("\\/")
    return c == p or c.startswith(p + os.sep)


def pick_data_dir(explicit: str, *, engine_dir: Path, windows: bool, local_appdata: str,
                  store_python: bool, home: Path) -> Path:
    """Where SQLite, uploads and generated media live (see _data_dir)."""
    if explicit:
        return Path(explicit).expanduser()
    if windows and "onedrive" in str(engine_dir).lower():
        legacy = Path(local_appdata) / "master-engine" / "data" if local_appdata else None
        # The Store Python's %LOCALAPPDATA% is its private storage: new installs go to the home
        # folder instead, while existing data stays put (the launch check flags it).
        if store_python and not (legacy and (legacy / "engine.db").exists()):
            return home / "LumiskData"
        if legacy:
            return legacy
    return engine_dir / "data"


def data_dir_at_risk(path: Path, *, store_python: bool, local_appdata: str, appdata: str) -> bool:
    """True when the data folder is under AppData on the Store Python. New files written there
    (the database's -wal journal, backups) go to the app's private storage, which resetting or
    uninstalling the app deletes, even when the folder itself exists in the real AppData.
    AppData\\Local\\Temp isn't redirected."""
    if not store_python:
        return False
    for base in (local_appdata, appdata):
        if base and _inside(path, Path(base)) and not _inside(path, Path(base) / "Temp"):
            return True
    return False


def _data_dir() -> Path:
    """Folder for SQLite, uploads and generated media.

    SQLite misbehaves in folders a sync client (OneDrive, Dropbox) locks while uploading, so
    when the repo lives inside OneDrive on Windows, the data goes to %LOCALAPPDATA%, or to
    ~/LumiskData on the Microsoft Store Python. Override with ENGINE_DATA_DIR.
    """
    explicit = env("ENGINE_DATA_DIR") or (str(Path(tempfile.gettempdir()) / "lumisk") if HOSTED else "")
    path = pick_data_dir(explicit, engine_dir=ENGINE_DIR, windows=os.name == "nt",
                         local_appdata=os.environ.get("LOCALAPPDATA", ""), store_python=is_store_python(),
                         home=Path.home())
    path.mkdir(parents=True, exist_ok=True)
    (path / "media").mkdir(exist_ok=True)
    return path


DATA_DIR = _data_dir()
MEDIA_DIR = DATA_DIR / "media"
DATA_DIR_AT_RISK = data_dir_at_risk(DATA_DIR, store_python=is_store_python(),
                                    local_appdata=os.environ.get("LOCALAPPDATA", ""),
                                    appdata=os.environ.get("APPDATA", ""))


def _engine_secret() -> str:
    """Secret used to sign sessions and encrypt provider keys at rest."""
    configured = env("ENGINE_SECRET")
    if configured:
        return configured
    if HOSTED:  # one made up here would be lost, and with it every sign-in and saved key
        raise RuntimeError("ENGINE_SECRET must be set for a hosted Lumisk.")
    secret_file = DATA_DIR / ".engine_secret"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()
    value = secrets.token_urlsafe(48)
    secret_file.write_text(value, encoding="utf-8")
    log.warning("ENGINE_SECRET not set; generated one at %s", secret_file)
    return value


@dataclass(frozen=True)
class Settings:
    app_env: str = env("APP_ENV", "development")
    brand_name: str = env("NEXT_PUBLIC_BRAND_NAME", "Lumisk")
    public_url: str = _public_url()
    hosted: bool = HOSTED
    # The website answers this computer only, nobody else on the network. scripts/dev.mjs and fast.mjs set it.
    only_here: bool = env_bool("LUMISK_ONLY_HERE", False)
    redis_url: str = env("REDIS_URL")
    internal_proxy_secret: str = env("INTERNAL_PROXY_SECRET")

    # Providers
    mock_providers: str = env("MOCK_PROVIDERS", "auto").lower()  # auto | on | off
    mock_failure_rate: float = env_float("MOCK_FAILURE_RATE", 0.05)
    mock_speed: float = max(0.2, env_float("MOCK_SPEED", 1.0))
    ollama_mode: str = env("OLLAMA", "auto").lower()  # auto | off
    ollama_url: str = env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    # How long Ollama keeps a model in memory after an answer (Ollama's own default is 5m).
    ollama_keep_alive: str = env("OLLAMA_KEEP_ALIVE", "5m")
    # Auto only loads a local model when this computer has the memory for it, so a fallback
    # never makes the whole machine lag. off = load it whatever the free memory.
    local_memory_guard: bool = env_bool("LOCAL_MEMORY_GUARD", True)

    # Accounts & abuse
    admin_emails: tuple[str, ...] = tuple(e.lower() for e in env_list("ADMIN_EMAILS"))
    guest_trial_messages: int = env_int("GUEST_TRIAL_MESSAGES", 3)
    guests_per_ip_per_day: int = env_int("GUESTS_PER_IP_PER_DAY", 6)
    moderation: str = env("MODERATION", "basic").lower()  # basic | openai | off
    # New accounts get their free credits only after confirming their email address.
    require_email_verification: bool = env_bool("REQUIRE_EMAIL_VERIFICATION", True)
    signups_per_ip_per_day: int = env_int("SIGNUPS_PER_IP_PER_DAY", 3)
    # Most credits one free account can spend in a UTC day (0 = no cap).
    free_daily_credit_cap: int = env_int("FREE_DAILY_CREDIT_CAP", 60)
    # Cloudflare Turnstile at sign-up (on when the secret is set; the site key goes in NEXT_PUBLIC_TURNSTILE_SITE_KEY).
    turnstile_secret_key: str = env("TURNSTILE_SECRET_KEY")

    # Outgoing email (verification links): Resend, or any SMTP server.
    mail_from: str = env("MAIL_FROM")
    resend_api_key: str = env("RESEND_API_KEY")
    smtp_host: str = env("SMTP_HOST")
    smtp_port: int = env_int("SMTP_PORT", 587)
    smtp_user: str = env("SMTP_USER")
    smtp_password: str = env("SMTP_PASSWORD")
    smtp_ssl: bool = env_bool("SMTP_SSL", False)  # true = implicit TLS (port 465); otherwise STARTTLS

    # Engine timing
    health_interval_s: int = env_int("HEALTH_INTERVAL_SECONDS", 60)
    request_budget_s: int = env_int("REQUEST_BUDGET_SECONDS", 180)
    build_budget_s: int = env_int("BUILD_BUDGET_SECONDS", 480)
    # The host stops every request after a while (Vercel: 300 s). Work ends before that, so its answer is saved. 0 = no limit.
    max_run_s: int = env_int("MAX_RUN_SECONDS", 270 if HOSTED else 0)
    max_jobs: int = env_int("MAX_JOBS", 40)  # answers being made at the same time; the rest wait in line, paid plans first
    # Hedged requests: when a model sends nothing for a while, a backup on another provider starts
    # in parallel and the first to answer wins. Faster answers for a little extra spend; off = sequential.
    hedge_requests: bool = env_bool("HEDGE_REQUESTS", True)
    hedge_after_s: float = max(1.0, env_float("HEDGE_AFTER_SECONDS", 6.0))
    # Team mode without asking, on paid plans (users can switch it off in Settings):
    # off | hard (hard questions get 2-3 models drafting + a merge) | always (every non-easy question).
    auto_team: str = env("AUTO_TEAM", "hard").lower()
    # Parse Python/JSON code blocks in answers (never run them); a second model fixes blocks that don't parse.
    code_check: bool = env_bool("CODE_CHECK", True)

    # Agent mode: a model works in a private sandbox (terminal, files) and reads the web, step by step.
    # auto = E2B when E2B_API_KEY is set, else the demo sandbox in development and off in production.
    sandbox_mode: str = env("SANDBOX", "auto").lower()  # auto | e2b | demo | off
    sandbox_idle_minutes: int = max(1, env_int("SANDBOX_IDLE_MINUTES", 5))  # then it pauses (not billed)
    sandbox_command_timeout_s: int = max(5, env_int("SANDBOX_COMMAND_TIMEOUT_SECONDS", 120))
    sandbox_cost_per_hour: float = env_float("SANDBOX_COST_PER_HOUR", 0.12)  # E2B, 2 vCPU + 1 GiB
    agent_max_steps: int = max(1, env_int("AGENT_MAX_STEPS", 40))
    agent_budget_s: int = max(60, env_int("AGENT_BUDGET_SECONDS", 1_800))

    # Billing
    stripe_secret_key: str = env("STRIPE_SECRET_KEY")
    stripe_webhook_secret: str = env("STRIPE_WEBHOOK_SECRET")

    # Alerts
    discord_webhook_url: str = env("ALERT_DISCORD_WEBHOOK_URL")
    telegram_bot_token: str = env("ALERT_TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = env("ALERT_TELEGRAM_CHAT_ID")
    alert_email: str = env("ALERT_EMAIL")  # also email alerts here (needs the email settings above)

    # Engine-wide budget on real provider cost, in USD (0 = no cap). Past it, only free
    # (local) models answer until the period ends; admins get an alert at 80 % and 100 %.
    spend_cap_daily_usd: float = env_float("SPEND_CAP_DAILY_USD", 0.0)
    spend_cap_monthly_usd: float = env_float("SPEND_CAP_MONTHLY_USD", 0.0)

    # Scheduled tasks (routines.py)
    routines: bool = env_bool("ROUTINES", not HOSTED)  # a hosted engine sleeps, so it can't keep the time

    # SQLite backups
    backups: bool = env_bool("BACKUPS", True)
    backup_dir: str = env("BACKUP_DIR")  # default: <data folder>/backups
    backup_interval_hours: int = max(1, env_int("BACKUP_INTERVAL_HOURS", 24))
    backup_keep: int = max(1, env_int("BACKUP_KEEP", 14))

    # Error reporting (https://sentry.io)
    sentry_dsn: str = env("SENTRY_DSN")
    sentry_traces_sample_rate: float = env_float("SENTRY_TRACES_SAMPLE_RATE", 0.0)

    secret: str = field(default_factory=_engine_secret)

    @property
    def is_dev(self) -> bool:
        """Test mode. Never online, whatever APP_ENV says: a forgotten or misspelt setting must not open test shortcuts."""
        online = self.hosted or self.public_url.lower().startswith("https://")
        return not online and self.app_env.strip().lower() in ("development", "dev", "local", "test")

    @property
    def private_here(self) -> bool:
        """Only the person at this computer can be asking: links and demo accounts may be shown to them."""
        return self.is_dev and self.only_here

    @property
    def stripe_enabled(self) -> bool:
        return bool(self.stripe_secret_key)


settings = Settings()
