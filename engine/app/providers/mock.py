"""Simulated provider adapter.

Streams prompt-aware replies at a realistic pace and fails now and then (rate
limits, 5xx, timeouts, even mid-stream) so failover is exercised for real. The
admin dashboard can force an outage on any simulator.
"""
from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ..config import settings
from . import mock_content
from .base import GenerateRequest, ImageResult, ModelSpec, ProviderAdapter, ProviderError, ProviderSpec, StreamChunk, Usage
from .catalog import MOCK_FLAKINESS


@dataclass
class MockRuntime:
    """Admin-controllable simulator state (outages, failure rates)."""

    outage: dict[str, bool] = field(default_factory=dict)
    failure_rate: dict[str, float] = field(default_factory=dict)
    # Failover drill: answer every call with "401 key rejected", like a revoked API key.
    rejected_key: dict[str, bool] = field(default_factory=dict)

    def rate(self, provider_id: str) -> float:
        if provider_id in self.failure_rate:
            return self.failure_rate[provider_id]
        return min(0.9, settings.mock_failure_rate * MOCK_FLAKINESS.get(provider_id, 1.0))


def _simulated_error(kind: str) -> ProviderError:
    if kind == "rate_limit":
        return ProviderError("rate_limit", "Simulated 429: too many requests", status=429, retry_after=20)
    if kind == "timeout":
        return ProviderError("timeout", "Simulated timeout")
    if kind == "auth":
        return ProviderError("auth", "Simulated 401: API key rejected", status=401)
    return ProviderError("server", "Simulated 502: upstream error", status=502)


def _split(text: str, pieces: int) -> list[str]:
    """Split text into ~`pieces` chunks on whitespace boundaries."""
    if pieces <= 1 or len(text) < 2:
        return [text]
    size = max(1, len(text) // pieces)
    out: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        while end < len(text) and not text[end].isspace() and end - start < size * 2:
            end += 1
        out.append(text[start:end])
        start = end
    return out


class MockAdapter(ProviderAdapter):
    kind = "mock"

    def __init__(self, spec: ProviderSpec, runtime: MockRuntime):
        self.spec = spec
        self.runtime = runtime

    def _roll_failure(self) -> tuple[str | None, bool]:
        if self.runtime.rejected_key.get(self.spec.id):
            return "auth", False
        if self.runtime.outage.get(self.spec.id):
            return "server", False
        if random.random() < self.runtime.rate(self.spec.id):
            return random.choice(["rate_limit", "server", "server", "timeout"]), random.random() < 0.35
        return None, False

    async def generate(self, model: ModelSpec, req: GenerateRequest, api_key: str | None) -> AsyncIterator[StreamChunk]:
        speed = settings.mock_speed
        await asyncio.sleep(model.ttft_ms * random.uniform(0.6, 1.3) / 1000 / speed)
        failure, mid_stream = self._roll_failure()
        if failure and not mid_stream:
            raise _simulated_error(failure)

        text = mock_content.respond(model, req)
        est_tokens = max(1, len(text) // 4)
        long_output = req.role in ("coder", "editor")
        duration = min(est_tokens / max(model.speed_tps, 1.0), 9.0 if long_output else 6.0) / speed
        pieces = max(1, min(len(text.split()), int(duration * 28)))
        chunks = _split(text, pieces)
        delay = duration / max(1, len(chunks))
        fail_at = int(len(chunks) * random.uniform(0.2, 0.5)) if failure else -1

        for index, chunk in enumerate(chunks):
            if index == fail_at:
                raise _simulated_error(failure or "server")
            yield StreamChunk(text=chunk)
            await asyncio.sleep(delay)

        prompt_chars = len(req.system or "") + sum(len(str(m.get("content", ""))) for m in req.messages)
        yield StreamChunk(usage=Usage(input_tokens=prompt_chars // 4, output_tokens=est_tokens), finish_reason="stop")

    async def health_check(self, api_key: str | None) -> tuple[bool, str]:
        if self.runtime.outage.get(self.spec.id):
            return False, "simulated outage"
        return True, "ok"

    async def generate_image(self, model: ModelSpec, prompt: str, api_key: str | None) -> ImageResult:
        await asyncio.sleep(random.uniform(1.2, 2.4) / settings.mock_speed)
        failure, _ = self._roll_failure()
        if failure:
            raise _simulated_error(failure)
        return ImageResult(mock_content.svg_art(prompt).encode(), "image/svg+xml")
