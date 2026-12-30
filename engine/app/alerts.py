"""Admin alerts (Discord / Telegram / email) when a key expires, a provider goes down, a
backup fails or spend nears its cap. Without any channel set, alerts go to the log (and
provider problems to the health_events table)."""
from __future__ import annotations

import logging
import time

import httpx

from .config import settings

log = logging.getLogger("engine.alerts")

_last_sent: dict[str, float] = {}
_DEDUPE_SECONDS = 600


async def send_alert(title: str, message: str, http: httpx.AsyncClient | None = None) -> None:
    key = f"{title}:{message}"
    now = time.monotonic()
    if now - _last_sent.get(key, -1e9) < _DEDUPE_SECONDS:
        return
    _last_sent[key] = now
    log.warning("ALERT %s - %s", title, message)
    text = f"[{settings.brand_name} engine] {title}\n{message}"
    if http is not None:
        try:
            if settings.discord_webhook_url:
                await http.post(settings.discord_webhook_url, json={"content": text[:1900]}, timeout=8)
            if settings.telegram_bot_token and settings.telegram_chat_id:
                await http.post(
                    f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
                    json={"chat_id": settings.telegram_chat_id, "text": text[:3900]},
                    timeout=8,
                )
        except Exception as exc:  # alerts are best effort
            log.warning("Alert delivery failed: %s", type(exc).__name__)
    if settings.alert_email:
        from . import mailer

        await mailer.send(settings.alert_email, f"[{settings.brand_name}] {title}", text)


def channels() -> list[str]:
    """Where alerts go right now (for the launch checklist)."""
    out = []
    if settings.discord_webhook_url:
        out.append("discord")
    if settings.telegram_bot_token and settings.telegram_chat_id:
        out.append("telegram")
    if settings.alert_email:
        out.append("email")
    return out
