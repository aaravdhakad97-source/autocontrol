"""Cloudflare Turnstile at sign-up. On when TURNSTILE_SECRET_KEY is set; the browser
widget uses NEXT_PUBLIC_TURNSTILE_SITE_KEY (a site key is public by design)."""
from __future__ import annotations

import logging

import httpx

from .config import settings
from .errors import ApiError

log = logging.getLogger("engine.captcha")

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def enabled() -> bool:
    return bool(settings.turnstile_secret_key)


async def _siteverify(token: str, ip: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.post(SITEVERIFY_URL, data={
                "secret": settings.turnstile_secret_key, "response": token, "remoteip": ip,
            })
        return res.status_code == 200 and bool(res.json().get("success"))
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Turnstile check couldn't run (%s); refusing the sign-up", type(exc).__name__)
        return False


async def verify(token: str | None, ip: str) -> None:
    """Raise ApiError unless the Turnstile token is valid (no-op while Turnstile is off)."""
    if not enabled():
        return
    if not token:
        raise ApiError(400, "captcha_required", "Please complete the quick check above the button.")
    if not await _siteverify(token, ip):
        raise ApiError(400, "captcha_failed", "The anti-bot check didn't pass. Please try it once more.")
