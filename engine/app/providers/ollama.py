"""Adapter for local models served by Ollama (http://127.0.0.1:11434).

Free and private, but speed depends entirely on your hardware; the router learns the
real tokens/sec from each request and weighs that against cloud models.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..config import settings
from . import sysmem
from .base import GenerateRequest, ModelSpec, ProviderAdapter, ProviderError, ProviderSpec, StreamChunk, Usage

# Local models can take a while to load into memory on the first request.
_TIMEOUT = httpx.Timeout(connect=5.0, read=180.0, write=30.0, pool=10.0)

# Local generations running right now. While a model generates, a laptop CPU is saturated and
# Ollama answers other calls slowly, so health probes would time out on a server that is fine.
_in_flight = 0

# When each local model last finished an answer: Ollama keeps it loaded for keep_alive after that.
_last_used: dict[str, float] = {}

# Memory left for the system, the browser and this app after a model loads.
HEADROOM_BYTES = 1024**3


def busy() -> bool:
    return _in_flight > 0


def keep_alive_seconds(value: str | None = None) -> float:
    """OLLAMA_KEEP_ALIVE as seconds ("5m", "90s", "1h", "300"; negative = forever)."""
    match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*([smh]?)\s*", value if value is not None else settings.ollama_keep_alive)
    if not match:
        return 300.0
    amount = float(match.group(1))
    if amount < 0:
        return float("inf")
    return amount * {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]


def fits_in_memory(model: ModelSpec) -> bool:
    """Whether loading this local model now leaves the computer responsive. A model that answered in the
    last few minutes is most likely still loaded, so it needs no more memory."""
    if not model.is_local or not settings.local_memory_guard:
        return True
    if time.monotonic() - _last_used.get(model.id, float("-inf")) < keep_alive_seconds() - 15:
        return True
    size = int(model.params.get("size_bytes") or 0)
    free = sysmem.available_bytes()
    if size <= 0 or free is None:
        return True  # unknown: don't stand in the way
    return free >= size * 1.15 + HEADROOM_BYTES


class OllamaAdapter(ProviderAdapter):
    kind = "ollama"

    def __init__(self, spec: ProviderSpec, http: httpx.AsyncClient):
        self.spec = spec
        self.http = http
        self.last_tps: dict[str, float] = {}

    async def generate(self, model: ModelSpec, req: GenerateRequest, api_key: str | None) -> AsyncIterator[StreamChunk]:
        global _in_flight
        _in_flight += 1
        try:
            async for chunk in self._generate(model, req):
                yield chunk
        finally:
            _in_flight -= 1
            _last_used[model.id] = time.monotonic()

    async def _generate(self, model: ModelSpec, req: GenerateRequest) -> AsyncIterator[StreamChunk]:
        messages: list[dict[str, Any]] = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        for m in req.messages:
            turn: dict[str, Any] = {"role": m["role"], "content": m.get("content") or ""}
            if m.get("images") and m["role"] == "user" and "vision" in model.capabilities:
                turn["images"] = [img["data"] for img in m["images"]]  # Ollama takes bare base64
            messages.append(turn)
        body: dict[str, Any] = {
            "model": model.api_name,
            "messages": messages,
            "stream": True,
            "keep_alive": settings.ollama_keep_alive,  # frees the memory a few minutes after the last answer
            "options": {"num_predict": max(256, min(req.max_tokens, model.max_output))},
        }
        if req.temperature is not None:
            body["options"]["temperature"] = req.temperature
        if model.params.get("thinking"):
            body["think"] = req.difficulty == "hard"  # only pay the thinking cost on hard tasks
        usage: Usage | None = None
        try:
            async with self.http.stream("POST", f"{self.spec.base_url}/api/chat", json=body, timeout=_TIMEOUT) as resp:
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode(errors="replace")[:300]
                    raise ProviderError.from_status(resp.status_code, raw)
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if obj.get("error"):
                        raise ProviderError("server", str(obj["error"])[:300])
                    message = obj.get("message") or {}
                    if message.get("thinking"):
                        yield StreamChunk(thinking=message["thinking"])
                    if message.get("content"):
                        yield StreamChunk(text=message["content"])
                    if obj.get("done"):
                        usage = Usage(int(obj.get("prompt_eval_count") or 0), int(obj.get("eval_count") or 0))
                        duration = (obj.get("eval_duration") or 0) / 1e9
                        if duration > 0 and usage.output_tokens:
                            self.last_tps[model.id] = usage.output_tokens / duration
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "local model timed out") from exc
        except httpx.TransportError as exc:
            raise ProviderError("network", "Ollama is not reachable") from exc
        yield StreamChunk(usage=usage, finish_reason="stop")

    async def health_check(self, api_key: str | None) -> tuple[bool, str]:
        if busy():
            return True, "busy generating"  # a running request proves it is up; its own errors still count
        try:
            resp = await self.http.get(f"{self.spec.base_url}/api/tags", timeout=8.0)
            return resp.status_code == 200, f"status {resp.status_code}"
        except httpx.TimeoutException:
            return False, "slow to answer"
        except httpx.HTTPError:
            return False, "unreachable"

    async def list_models(self, api_key: str | None) -> list[dict[str, Any]]:
        resp = await self.http.get(f"{self.spec.base_url}/api/tags", timeout=3.0)
        resp.raise_for_status()
        return resp.json().get("models", [])

    async def show(self, name: str) -> dict[str, Any]:
        try:
            resp = await self.http.post(f"{self.spec.base_url}/api/show", json={"model": name}, timeout=5.0)
            return resp.json() if resp.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return {}
