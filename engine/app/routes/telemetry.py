"""Browser error reports (from the web app's error boundaries and window.onerror)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .. import observability
from ..deps import client_ip
from ..ratelimit import limiter

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


class ClientErrorIn(BaseModel):
    kind: str = Field(default="error", max_length=40)
    message: str = Field(max_length=2_000)
    stack: str = Field(default="", max_length=8_000)
    path: str = Field(default="", max_length=500)
    digest: str = Field(default="", max_length=200)


@router.post("/client-error", status_code=204)
async def client_error(body: ClientErrorIn, request: Request) -> None:
    # Quietly drop floods instead of answering 429 (the page is already in trouble).
    allowed, _ = await limiter.hit(f"client-error:{client_ip(request)}", 20, 600)
    if allowed:
        observability.capture_client_error(body.kind, body.message, body.stack, body.path, body.digest)
