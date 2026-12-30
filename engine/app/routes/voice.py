"""Voice: speech-to-text and text-to-speech on the server.

The browser's own speech engine is the free default for voice chat and dictation. These
endpoints add natural voices and transcription for browsers that have none (Firefox) and for the
Lumisk app (hey Lumisk), using the provider keys the engine already holds. Transcription tries
each provider that has a key until one answers. Members only, rate limited, 1 credit per call
(the app's live words while you're still speaking are free: the finished sentence is what counts).
Audio is processed in memory and never stored.
"""
from __future__ import annotations

import base64
import logging
import re
import time
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from .. import credits
from ..db import get_session
from ..deps import client_ip, require_app_user, require_member, require_user
from ..errors import ApiError
from ..models import UsageEvent, User
from ..providers.base import ProviderError
from ..providers.registry import registry
from ..ratelimit import enforce
from ..spend import guard as spend_guard
from .common import require_confirmed_email

log = logging.getLogger("engine.voice")
router = APIRouter(prefix="/voice", tags=["voice"])

MB = 1024 * 1024
MAX_AUDIO_BYTES = 25 * MB  # the providers' own limit
TTS_MAX_CHARS = 4_000
CREDITS_PER_CALL = 1
LIVE_MAX_BYTES = int(1.5 * MB)  # about 45 seconds: a spoken command so far
VOICES = ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse")
# In the order they are tried. Gemini is last: its free tier may use what it is sent to improve Google's products.
STT_MODELS = {"groq": "whisper-large-v3-turbo", "cloudflare": "@cf/openai/whisper-large-v3-turbo", "openai": "gpt-4o-mini-transcribe",
              "deepinfra": "openai/whisper-large-v3-turbo", "mistral": "voxtral-mini-latest", "google": "gemini-flash-lite-latest"}
# Google counts its free limits per model: when the first one's is used up, this one still hears.
STT_SPARE = {"google": "gemini-3.1-flash-lite"}
TTS_MODEL = "gpt-4o-mini-tts"
# Rough list prices, for the spend cap and the admin's cost view.
STT_USD_PER_MB = {"openai": 0.003, "groq": 0.001, "cloudflare": 0.0005, "deepinfra": 0.0005, "mistral": 0.002, "google": 0.0005}  # ~1 MB of compressed speech is about a minute
TTS_USD_PER_1K_CHARS = 0.015

_AUDIO_MAGIC = (
    (b"\x1aE\xdf\xa3", "audio/webm", "webm"),
    (b"OggS", "audio/ogg", "ogg"),
    (b"fLaC", "audio/flac", "flac"),
    (b"ID3", "audio/mpeg", "mp3"),
    (b"\xff\xfb", "audio/mpeg", "mp3"),
    (b"\xff\xf3", "audio/mpeg", "mp3"),
    (b"\xff\xf2", "audio/mpeg", "mp3"),
)


def sniff_audio(head: bytes) -> tuple[str, str] | None:
    """(mime, extension) from the first bytes, or None if it isn't audio we accept."""
    for magic, mime, ext in _AUDIO_MAGIC:
        if head.startswith(magic):
            return mime, ext
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav", "wav"
    if head[4:8] == b"ftyp":
        return "audio/mp4", "m4a"
    return None


def _backends(kind: str) -> list[tuple[str, str]]:
    """(provider, base_url) pairs that can do STT ("stt") or TTS ("tts") with a usable key right now, best first."""
    found = []
    for pid in tuple(STT_MODELS) if kind == "stt" else ("openai",):
        spec = registry.providers.get(pid)
        if spec is not None and spec.base_url and registry.keys.has_usable(pid):
            found.append((pid, spec.base_url.rstrip("/")))
    return found


def _backend(kind: str) -> tuple[str, str] | None:
    return next(iter(_backends(kind)), None)


def can_transcribe() -> bool:
    return bool(_backends("stt"))


def _stt_request(provider: str, base: str, secret: str, data: bytes, kind: tuple[str, str], language: str,
                 hint: str, model: str | None = None) -> dict[str, Any]:
    """The HTTP request that asks one provider for a transcript."""
    headers = {"Authorization": f"Bearer {secret}"}
    model = model or STT_MODELS[provider]
    if provider == "cloudflare":  # Workers AI's own endpoint takes base64 in JSON
        body: dict[str, Any] = {"audio": base64.b64encode(data).decode("ascii")}
        if language:
            body["language"] = language
        if hint:
            body["initial_prompt"] = hint
        return {"url": f"{base.removesuffix('/v1')}/run/{model}", "headers": headers, "json": body}
    if provider == "google":  # Gemini hears audio in a chat message
        ask = "Transcribe this recording word for word. Reply with only the words spoken, nothing else. If nobody speaks, reply with nothing."
        if hint:
            ask += f" Words that may come up: {hint}"
        return {"url": f"{base}/chat/completions", "headers": headers, "json": {"model": model, "messages": [
            {"role": "user", "content": [{"type": "text", "text": ask}, {"type": "input_audio", "input_audio": {
                "data": base64.b64encode(data).decode("ascii"), "format": kind[1]}}]}]}}
    fields = {"model": model, "response_format": "json"}
    if provider == "mistral":
        fields.pop("response_format")
    if language:
        fields["language"] = language
    if hint and provider != "mistral":
        fields["prompt"] = hint
    return {"url": f"{base}/audio/transcriptions", "headers": headers, "data": fields,
            "files": {"file": (f"speech.{kind[1]}", data, kind[0])}}


def _stt_text(provider: str, body: Any) -> str:
    if provider == "cloudflare":
        body = body.get("result") or {}
    if provider == "google":
        message = ((body.get("choices") or [{}])[0].get("message") or {})
        return str(message.get("content") or "").strip()
    return str(body.get("text") or "").strip()


def capabilities() -> dict[str, Any]:
    stt, tts = _backend("stt"), _backend("tts")
    return {
        "stt": stt[0] if stt else None,
        "tts": tts[0] if tts else None,
        "voices": list(VOICES) if tts else [],
        "credits_per_call": CREDITS_PER_CALL,
        "max_tts_chars": TTS_MAX_CHARS,
    }


@router.get("/capabilities")
async def get_capabilities(user: User = Depends(require_user)) -> dict[str, Any]:
    return capabilities() | {"server_voice": not user.is_guest}


async def _guard(request: Request, user: User, session: AsyncSession, live: bool = False) -> None:
    require_confirmed_email(user)
    if user.abuse_flag:
        raise ApiError(403, "account_restricted", "This account is restricted. Please contact support.")
    if live:
        await enforce(f"voice-live:{user.id}", 1_500, 3_600, "That's a lot of voice in the last hour. Please wait a little.")
    else:
        await enforce(f"voice:{user.id}", 240, 3_600, "That's a lot of voice in the last hour. Please wait a little.")
    await enforce(f"voice-ip:{client_ip(request)}", 3_000 if live else 600, 3_600, "Too many voice requests from this network. Please wait a little.")
    if spend_guard.blocked:
        raise ApiError(503, "voice_paused", "Server voice is paused for now. Your browser's voice still works.")
    if await credits.balance_of(session, user.id) < CREDITS_PER_CALL:
        raise ApiError(402, "insufficient_credits", "You're out of credits. Your browser's own voice still works for free.",
                       {"needed": CREDITS_PER_CALL, "upgrade": True})


async def _charge(session: AsyncSession, user: User, provider: str, model: str, cost: float, latency_ms: int,
                  what: str, free: bool = False) -> None:
    try:
        if not free:
            await credits.debit(session, user.id, CREDITS_PER_CALL, "voice", note=what)
    except credits.InsufficientCredits:
        pass  # a race with another request: the work is done, don't fail it now
    session.add(UsageEvent(user_id=user.id, model_id=f"{provider}/{model}", provider_id=provider, role="voice",
                           input_tokens=0, output_tokens=0, cost_usd=round(cost, 6), latency_ms=latency_ms,
                           ttft_ms=None, success=True, error_kind=None))
    spend_guard.record(provider, cost)
    await session.commit()


def _provider_error(provider: str, status: int, text: str, key: Any) -> ApiError:
    """Map a provider failure to a safe message; park bad keys like chat requests do."""
    err = ProviderError.from_status(status, text[:300])
    # Google's 429 is about one model's free limit, not the key: its other models keep answering.
    if err.key_scoped and key is not None and not (provider == "google" and status == 429):
        registry.keys.report_failure(key, err)
    log.info("Voice call to %s failed (%s): %s", provider, err.kind, err.message)
    if err.kind == "rate_limit":
        return ApiError(429, "rate_limited", "The voice service is busy. Try again in a moment.")
    return ApiError(502, "voice_failed", "The voice service couldn't do that right now. Your browser's voice still works.")


@router.post("/transcribe")
async def transcribe(request: Request, user: User = Depends(require_app_user),
                     session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if user.is_guest:
        raise ApiError(403, "signup_required", "Create a free account to use this.")
    backend = _backend("stt")
    if backend is None:
        raise ApiError(503, "voice_unavailable", "Server transcription isn't set up. Use a browser with built-in speech (Chrome, Edge, Safari).")
    declared = request.headers.get("content-length", "")
    if not declared.isdigit():
        raise ApiError(411, "length_required", "The upload needs a Content-Length header.")
    if int(declared) > MAX_AUDIO_BYTES + MB:
        raise ApiError(413, "too_large", "That recording is too long. Keep it under about 20 minutes.")
    # Only the app's own key may ask for live words, and only for short pieces.
    live = request.query_params.get("live") == "1" and bool(getattr(request.state, "by_device", False)) and int(declared) <= LIVE_MAX_BYTES
    await _guard(request, user, session, live)
    form = await request.form(max_files=1, max_fields=4)
    upload = form.get("audio")
    if not isinstance(upload, UploadFile):
        raise ApiError(400, "no_audio", "Send the recording in a form field named audio.")
    data = await upload.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise ApiError(413, "too_large", "That recording is too long. Keep it under about 20 minutes.")
    if len(data) < 800:
        return {"text": "", "provider": backend[0]}  # a click, not speech
    kind = sniff_audio(data[:16])
    if kind is None:
        raise ApiError(415, "unsupported_audio", "That isn't a recording we can read (use webm, ogg, mp3, m4a, wav or flac).")
    language = str(form.get("language") or "")[:8].split("-")[0].lower()
    language = language if re.fullmatch(r"[a-z]{2}", language) else ""
    hint = re.sub(r"\s+", " ", str(form.get("hint") or ""))[:400]  # names the speaker may use (apps, "Lumisk")
    failure = ApiError(503, "voice_unavailable", "Server transcription is busy right now. Try again in a moment.")
    for provider, base in _backends("stt")[: 2 if live else None]:
        key = registry.keys.acquire(provider)
        if key is None:
            continue
        started = time.monotonic()
        used = STT_MODELS[provider]
        try:
            request_args = _stt_request(provider, base, key.secret, data, kind, language, hint)
            resp = await registry.http.post(request_args.pop("url"), timeout=9 if live else 30, **request_args)
            if resp.status_code in (429, 503) and provider in STT_SPARE:
                used = STT_SPARE[provider]
                request_args = _stt_request(provider, base, key.secret, data, kind, language, hint, used)
                resp = await registry.http.post(request_args.pop("url"), timeout=9 if live else 30, **request_args)
        except Exception:  # noqa: BLE001 - the next provider gets a turn
            failure = ApiError(502, "voice_failed", "The voice service couldn't be reached. Your browser's voice still works.")
            continue
        if resp.status_code >= 400:
            failure = _provider_error(provider, resp.status_code, resp.text, key)
            continue
        registry.keys.report_success(key)
        try:
            text = _stt_text(provider, resp.json())
        except (ValueError, AttributeError, IndexError, TypeError):
            text = ""
        latency = int((time.monotonic() - started) * 1000)
        await _charge(session, user, provider, used, len(data) / MB * STT_USD_PER_MB[provider], latency,
                      "Transcription", free=live)
        return {"text": text[:20_000], "provider": provider}
    raise failure


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=TTS_MAX_CHARS * 2)
    voice: str = "alloy"


@router.post("/speak")
async def speak(body: SpeakIn, request: Request, user: User = Depends(require_member),
                session: AsyncSession = Depends(get_session)) -> Response:
    backend = _backend("tts")
    if backend is None:
        raise ApiError(503, "voice_unavailable", "Natural voices aren't set up on this server. Your browser's voice still works.")
    await _guard(request, user, session)
    text = re.sub(r"\s+", " ", body.text).strip()[:TTS_MAX_CHARS]
    if not text:
        raise ApiError(400, "empty", "Nothing to say.")
    voice = body.voice if body.voice in VOICES else "alloy"
    provider, base = backend
    key = registry.keys.acquire(provider)
    if key is None:
        raise ApiError(503, "voice_unavailable", "Natural voices are busy right now. Try again in a moment.")
    started = time.monotonic()
    try:
        resp = await registry.http.post(
            f"{base}/audio/speech", timeout=90,
            headers={"Authorization": f"Bearer {key.secret}"},
            json={"model": TTS_MODEL, "voice": voice, "input": text, "response_format": "mp3",
                  "instructions": "Speak naturally and warmly, at a relaxed conversational pace."},
        )
    except Exception:
        raise ApiError(502, "voice_failed", "The voice service couldn't be reached. Your browser's voice still works.") from None
    if resp.status_code >= 400:
        raise _provider_error(provider, resp.status_code, resp.text, key)
    registry.keys.report_success(key)
    latency = int((time.monotonic() - started) * 1000)
    await _charge(session, user, provider, TTS_MODEL, len(text) / 1000 * TTS_USD_PER_1K_CHARS, latency, "Spoken answer")
    return Response(content=resp.content, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
