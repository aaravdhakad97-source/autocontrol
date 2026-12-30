"""Outgoing email through Resend's HTTP API or any SMTP server.

Set MAIL_FROM plus either RESEND_API_KEY or SMTP_HOST (+ SMTP_USER / SMTP_PASSWORD).
Without them, development prints the message to the engine console instead, so sign-up
still works on localhost. Recipient addresses are masked in every log line.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from .config import settings

log = logging.getLogger("engine.mail")

RESEND_URL = "https://api.resend.com/emails"


def configured() -> bool:
    return bool(settings.mail_from and (settings.resend_api_key or settings.smtp_host))


def service_name() -> str:
    if not configured():
        return "none"
    return "resend" if settings.resend_api_key else "smtp"


def mask_email(address: str) -> str:
    name, _, domain = (address or "").partition("@")
    return f"{name[:1]}***@{domain}" if domain else "***"


async def send(to: str, subject: str, text: str, html: str | None = None) -> bool:
    """Send one message. Returns False (never raises) when it couldn't be sent."""
    if not configured():
        if settings.is_dev:
            log.warning("No email service set (MAIL_FROM + RESEND_API_KEY or SMTP_HOST). "
                        "Email to %s, %r:\n%s", mask_email(to), subject, text)
        else:
            log.error("No email service set; couldn't send %r to %s", subject, mask_email(to))
        return False
    try:
        if settings.resend_api_key:
            payload = {"from": settings.mail_from, "to": [to], "subject": subject, "text": text}
            if html:
                payload["html"] = html
            async with httpx.AsyncClient(timeout=15) as client:
                res = await client.post(RESEND_URL, json=payload,
                                        headers={"Authorization": f"Bearer {settings.resend_api_key}"})
            if res.status_code >= 300:
                log.error("Resend refused an email to %s (HTTP %s)", mask_email(to), res.status_code)
                return False
            return True
        await asyncio.to_thread(_smtp_send, to, subject, text, html)
        return True
    except Exception as exc:  # network, TLS, auth: report the kind, never the credentials
        log.error("Sending email to %s failed (%s)", mask_email(to), type(exc).__name__)
        return False


def _smtp_send(to: str, subject: str, text: str, html: str | None) -> None:
    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    if settings.smtp_ssl:
        server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=20)
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
    with server:
        if not settings.smtp_ssl:
            server.starttls(context=context)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(msg)
