"""Error reporting: Sentry for the engine (when SENTRY_DSN is set) plus browser errors relayed
through POST /telemetry/client-error. Everything is scrubbed first: API keys, bearer tokens,
cookies, request bodies and email addresses never leave the server."""
from __future__ import annotations

import logging
import re
from typing import Any

from .config import settings

log = logging.getLogger("engine.errors")
security_log = logging.getLogger("engine.security")


def security_event(event: str, **details: Any) -> None:
    """Write down something that matters for security (sign-ins that fail, admin changes, new computers). Account
    ids and names of things only: never an email address, an IP address, a password or a token."""
    security_log.info("security event=%s %s", event, " ".join(f"{k}={str(v)[:120]!r}" for k, v in details.items()))

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{8,}"),
    re.compile(r"\bwhsec_[A-Za-z0-9]{8,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"\b(?:gsk|xai|pplx|fw|csk|re)[_-][A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{12,}=*"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)(\"?\s*[:=]\s*\"?)[^\s\"&,]{6,}"),
    re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
]

_enabled = False


def scrub(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(lambda m: (m.group(1) + m.group(2) + "[redacted]") if pattern.groups >= 2 else "[redacted]", text)
    return text


def _walk(value: Any, depth: int = 0) -> Any:
    if depth > 12:
        return value
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {k: _walk(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, depth + 1) for v in value]
    return value


def _before_send(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        for field in ("cookies", "data", "env"):
            request.pop(field, None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {k: v for k, v in headers.items()
                                  if k.lower() in {"user-agent", "content-type", "accept", "referer"}}
        if isinstance(request.get("query_string"), str):
            request["query_string"] = scrub(request["query_string"])
    event.pop("user", None)
    return _walk(event)


def init() -> bool:
    """Start Sentry when SENTRY_DSN is set. Returns True when reporting is on."""
    global _enabled
    if not settings.sentry_dsn:
        return False
    try:
        import sentry_sdk
    except ImportError:
        log.warning("SENTRY_DSN is set but sentry-sdk isn't installed: pip install -r requirements.txt")
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.app_env,
        release="lumisk-engine@0.1.0",
        traces_sample_rate=max(0.0, min(1.0, settings.sentry_traces_sample_rate)),
        before_send=_before_send,
        max_breadcrumbs=40,
    )
    _enabled = True
    log.info("Sentry error reporting is on (%s)", settings.app_env)
    return True


def enabled() -> bool:
    return _enabled


def capture_exception(exc: BaseException) -> None:
    if _enabled:
        import sentry_sdk

        sentry_sdk.capture_exception(exc)


def capture_client_error(kind: str, message: str, stack: str, path: str, digest: str) -> None:
    """A browser-side error. Always logged; sent to Sentry when it's on."""
    message, stack, path = scrub(message)[:500], scrub(stack)[:4000], scrub(path)[:300]
    log.warning("Browser %s on %s: %s", kind, path or "?", message)
    if not _enabled:
        return
    import sentry_sdk

    with sentry_sdk.new_scope() as scope:
        scope.set_tag("source", "browser")
        scope.set_tag("kind", kind)
        scope.set_context("browser_error", {"path": path, "stack": stack, "digest": digest[:100]})
        sentry_sdk.capture_message(f"[web] {message}", level="error")
