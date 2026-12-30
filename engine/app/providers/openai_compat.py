"""Adapter for every OpenAI-compatible Chat Completions API.

Covers OpenAI, Google Gemini (OpenAI endpoint), Groq, DeepSeek, Mistral, xAI,
Perplexity, OpenRouter, Together, Fireworks, Cerebras, the custom servers added in
the dashboard (LM Studio, vLLM, llama.cpp, LiteLLM...), ...
"""
from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import (
    GenerateRequest,
    ImageResult,
    ModelSpec,
    ProviderAdapter,
    ProviderError,
    ProviderSpec,
    StreamChunk,
    Usage,
    parse_retry_after,
)

_STREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)
# A model on this machine can spend minutes reading a long prompt before its first token.
_LOCAL_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
_GEMINI_THINKS = re.compile(r"gemini-(2\.5|[3-9]|flash-latest|pro-latest)", re.I)
_PER_DAY = re.compile(r"per[- ]day|daily (?:free )?(?:limit|allocation|quota|allowance)", re.I)
THINKING_ROOM = 12_000  # extra output tokens for models that think before they answer
_NO_KNOB: set[str] = set()  # models that rejected the thinking setting once: never sent it again


def _scrub(message: str, api_key: str | None) -> str:
    """Some APIs echo the key they rejected: it must never reach logs or the dashboard."""
    if api_key and len(api_key) >= 8 and api_key in message:
        return message.replace(api_key, "[key]")
    return message


def _error_text(raw: bytes | str) -> str:
    text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    try:
        data = json.loads(text)
        if isinstance(data, list) and data:  # Google wraps its errors in a list
            data = data[0]
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or text)[:300]
        return str(err)[:300]
    except (ValueError, AttributeError):
        return text[:300]


_RETRY_DELAY = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')


def _google_wait(raw: str) -> float | None:
    """How long a used-up free limit of Google's lasts: a daily one starts over at midnight in California (08:00 UTC, an hour
    earlier in summer), a limit per minute after the seconds it names. None when it doesn't say."""
    if re.search(r"PerDay|per day|limit: 0\b", raw):
        return (8 * 3_600 - time.time()) % 86_400
    told = _RETRY_DELAY.search(raw)
    return float(told.group(1)) + 2 if told else None


def _format_sources(citations: list[Any]) -> str:
    lines = ["", "", "**Sources**"]
    for i, item in enumerate(citations[:12], start=1):
        url = item if isinstance(item, str) else (item.get("url") if isinstance(item, dict) else None)
        if url:
            lines.append(f"{i}. <{url}>")
    return "\n".join(lines) if len(lines) > 3 else ""


def _piece(value: Any) -> str:
    """One streamed piece as text. Some servers (Cloudflare) send a piece like "10" as a JSON number: it must not be lost."""
    if isinstance(value, str):
        return value
    return str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else ""


class OpenAICompatAdapter(ProviderAdapter):
    kind = "openai_compat"

    def __init__(self, spec: ProviderSpec, http: httpx.AsyncClient):
        self.spec = spec
        self.http = http

    def _headers(self, api_key: str | None) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.spec.headers}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _body(self, model: ModelSpec, req: GenerateRequest) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        for m in req.messages:
            text = m.get("content") or ""
            images = m.get("images") or []
            if images and m["role"] == "user" and "vision" in model.capabilities:
                parts: list[dict[str, Any]] = [
                    {"type": "image_url", "image_url": {"url": f"data:{img['mime']};base64,{img['data']}"}}
                    for img in images
                ]
                if text:
                    parts.append({"type": "text", "text": text})
                messages.append({"role": "user", "content": parts})
            else:
                messages.append({"role": m["role"], "content": text})
        body: dict[str, Any] = {"model": model.api_name, "messages": messages, "stream": True}
        wanted = req.max_tokens
        if "reasoning" in model.capabilities or (self.spec.id == "google" and _GEMINI_THINKS.search(model.api_name)):  # thinking counts as output: without room for it the answer comes back empty
            wanted += min(THINKING_ROOM, max(2_000, req.max_tokens))
        limit = max(256, min(wanted, model.max_output))
        body[model.params.get("max_tokens_param", "max_tokens")] = limit
        if req.temperature is not None and not model.params.get("no_temperature"):
            body["temperature"] = req.temperature
        effort = model.params.get("reasoning_effort")
        if isinstance(effort, dict) and req.difficulty in effort:
            body["reasoning_effort"] = effort[req.difficulty]
        elif not model.params.get("no_reasoning_knob") and model.id not in _NO_KNOB:
            self._reasoning_knob(model, req, body)
        if self.spec.stream_usage:
            body["stream_options"] = {"include_usage": True}
        return body

    def _reasoning_knob(self, model: ModelSpec, req: GenerateRequest, body: dict[str, Any]) -> None:
        """How hard a thinking model thinks, from the request's difficulty: quick questions get quick answers,
        hard ones get the model's full reasoning. Only for APIs known to take the setting; if one still
        rejects it, the request is retried once without it (see generate)."""
        name = model.api_name.lower()
        level = {"easy": "low", "medium": "medium", "hard": "high"}.get(req.difficulty, "medium")
        if self.spec.id == "google" and re.search(r"gemini-(2\.5|[3-9])", name):
            if req.difficulty == "easy" and "2.5-flash" in name:
                level = "none"  # Flash can skip thinking: much faster first token for simple questions
            body["reasoning_effort"] = level
        elif self.spec.id == "openrouter" and "reasoning" in model.capabilities:
            body["reasoning"] = {"effort": "low" if req.max_tokens <= 2_000 else level}  # helpers think briefly
        elif self.spec.id == "cloudflare" and "gpt-oss" in name:
            body["reasoning_effort"] = level
        elif self.spec.id in ("groq", "cerebras") and re.search(r"gpt-oss|qwen3", name):
            body["reasoning_effort"] = level if "gpt-oss" in name else ("none" if req.difficulty == "easy" else "default")

    async def _open(self, url: str, body: dict[str, Any], api_key: str | None) -> httpx.Response:
        """Send the request and return the streaming response, or raise ProviderError for an error status."""
        request = self.http.build_request(
            "POST", url, json=body, headers=self._headers(api_key),
            timeout=_LOCAL_TIMEOUT if self.spec.is_local else _STREAM_TIMEOUT,
        )
        resp = await self.http.send(request, stream=True)
        if resp.status_code < 400:
            return resp
        try:
            raw = await resp.aread()
        finally:
            await resp.aclose()
        raise self._one_model(ProviderError.from_status(
            resp.status_code, _scrub(_error_text(raw), api_key), parse_retry_after(resp.headers)), raw.decode(errors="replace"))

    def _one_model(self, err: ProviderError, raw: str = "") -> ProviderError:
        """Refusals that only concern the model that was asked, so the key and its other models stay in use:
        Google counts its free limits per model, and OpenRouter passes on a busy host's "Provider returned error"."""
        if err.status == 429 and _PER_DAY.search(err.message):
            # A daily allowance, not a busy minute: asking again before it starts over (midnight UTC) only wastes time.
            err.retry_after = max(err.retry_after or 0.0, 86_400 - time.time() % 86_400)
        if self.spec.id == "google" and err.kind == "payment" and err.status == 429:
            err.kind, err.retry_after = "model_quota", _google_wait(raw or err.message)
        elif self.spec.id == "google" and err.kind == "server" and "high demand" in err.message:
            err.kind = "model_busy"
        elif self.spec.id == "openrouter" and err.kind in ("server", "rate_limit") and "provider returned error" in err.message.lower():
            err.kind = "model_busy"
        return err

    async def generate(self, model: ModelSpec, req: GenerateRequest, api_key: str | None) -> AsyncIterator[StreamChunk]:
        url = f"{self.spec.base_url}/chat/completions"
        body = self._body(model, req)
        finish: str | None = None
        usage: Usage | None = None
        citations: list[Any] | None = None
        try:
            try:
                resp = await self._open(url, body, api_key)
            except ProviderError as exc:
                knob = "reasoning_effort" in body or "reasoning" in body
                if exc.kind == "bad_request" and knob and not model.params.get("reasoning_effort"):
                    # This model doesn't take the thinking setting: remember that and retry without it.
                    _NO_KNOB.add(model.id)
                    body.pop("reasoning_effort", None)
                    body.pop("reasoning", None)
                    resp = await self._open(url, body, api_key)
                elif exc.kind == "bad_request" and "stream_options" in body and "stream_options" in exc.message:
                    # Some OpenAI-compatible servers reject stream_options: stop sending it and retry once.
                    self.spec.stream_usage = False
                    body.pop("stream_options")
                    resp = await self._open(url, body, api_key)
                else:
                    raise
            try:
                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                    except ValueError:
                        continue
                    if obj.get("error"):
                        raise self._one_model(ProviderError("server", _scrub(_error_text(payload), api_key)))
                    if obj.get("usage"):
                        u = obj["usage"]
                        usage = Usage(int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
                    if obj.get("citations"):
                        citations = obj["citations"]
                    for choice in obj.get("choices") or []:
                        delta = choice.get("delta") or {}
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        if thought := _piece(reasoning):
                            yield StreamChunk(thinking=thought)
                        content = delta.get("content")
                        if words := _piece(content):
                            yield StreamChunk(text=words)
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
            finally:
                await resp.aclose()
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", str(exc) or "timed out") from exc
        except httpx.TransportError as exc:
            raise ProviderError("network", str(exc) or "connection error") from exc

        if citations:
            sources = _format_sources(citations)
            if sources:
                yield StreamChunk(text=sources)
        if finish == "content_filter":
            finish = "refusal"
        yield StreamChunk(usage=usage, finish_reason=finish or "stop")

    async def health_check(self, api_key: str | None) -> tuple[bool, str]:
        try:
            resp = await self.http.get(f"{self.spec.base_url}/models", headers=self._headers(api_key), timeout=10.0)
        except httpx.HTTPError as exc:
            return False, type(exc).__name__
        if resp.status_code in (401, 403):
            return False, f"key rejected ({resp.status_code})"
        if resp.status_code >= 500:
            return False, f"server error ({resp.status_code})"
        return True, "ok"  # 2xx, or 404 for APIs without a /models route

    async def list_models(self, api_key: str | None) -> list[dict[str, Any]]:
        try:
            resp = await self.http.get(f"{self.spec.base_url}/models", headers=self._headers(api_key), timeout=15.0)
        except httpx.HTTPError as exc:
            raise ProviderError("network", type(exc).__name__) from exc
        if resp.status_code >= 400:
            raise ProviderError.from_status(resp.status_code, _scrub(_error_text(resp.content), api_key))
        try:
            data = resp.json()
        except ValueError:
            raise ProviderError("server", "the /models answer wasn't JSON") from None
        items = data.get("data", data) if isinstance(data, dict) else data
        out: list[dict[str, Any]] = []
        for item in items or []:
            if isinstance(item, dict) and item.get("id"):
                out.append({**item, "id": str(item["id"]).removeprefix("models/")})
        return out

    async def generate_image(self, model: ModelSpec, prompt: str, api_key: str | None) -> ImageResult:
        if model.params.get("workers_ai"):
            return await self._workers_ai_image(model, prompt, api_key)
        body: dict[str, Any] = {"model": model.api_name, "prompt": prompt[:3800], "n": 1, "size": "1024x1024"}
        if model.params.get("image_quality"):
            body["quality"] = model.params["image_quality"]
        try:
            resp = await self.http.post(
                f"{self.spec.base_url}/images/generations", json=body, headers=self._headers(api_key), timeout=180.0
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "image generation timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("network", type(exc).__name__) from exc
        if resp.status_code >= 400:
            raise ProviderError.from_status(resp.status_code, _scrub(_error_text(resp.content), api_key),
                                            parse_retry_after(resp.headers))
        item = (resp.json().get("data") or [{}])[0]
        if item.get("b64_json"):
            return ImageResult(base64.b64decode(item["b64_json"]), "image/png")
        if item.get("url"):
            img = await self.http.get(item["url"], timeout=60.0)
            return ImageResult(img.content, img.headers.get("content-type", "image/png"))
        raise ProviderError("server", "no image returned")

    async def _workers_ai_image(self, model: ModelSpec, prompt: str, api_key: str | None) -> ImageResult:
        """Cloudflare Workers AI's own endpoint: JSON in, a base64 JPEG back (it has no OpenAI-style image route)."""
        url = f"{self.spec.base_url.removesuffix('/v1')}/run/{model.api_name}"
        body = {"prompt": prompt[:2000], "steps": int(model.params.get("steps", 4))}
        try:
            resp = await self.http.post(url, json=body, headers=self._headers(api_key), timeout=120.0)
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "image generation timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("network", type(exc).__name__) from exc
        if resp.status_code >= 400:
            raise ProviderError.from_status(resp.status_code, _scrub(_error_text(resp.content), api_key),
                                            parse_retry_after(resp.headers))
        if resp.headers.get("content-type", "").startswith("image/"):
            return ImageResult(resp.content, resp.headers["content-type"].split(";")[0])
        try:
            image = (resp.json().get("result") or {}).get("image")
            data = base64.b64decode(image) if image else b""
        except (ValueError, TypeError) as exc:
            raise ProviderError("server", "the picture couldn't be read") from exc
        if not data:
            raise ProviderError("server", "no image returned")
        return ImageResult(data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
