"""Anthropic adapter (official `anthropic` Python SDK).

* Streams text deltas; adaptive-thinking summaries are forwarded as `thinking`
  chunks so the UI can show what the model is reasoning about.
* The engine's difficulty maps to Claude's `output_config.effort`.
* Opus/Sonnet/Fable requests opt into Anthropic's server-side refusal fallbacks
  (`fallbacks="default"`), the provider-sanctioned way to handle false-positive
  refusals. The engine itself never re-routes a refusal to another provider.
* SDK retries are off (max_retries=0): the engine's own failover (other key, then
  other model) reacts faster than waiting on one provider.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import anthropic

from .base import GenerateRequest, ModelSpec, ProviderAdapter, ProviderError, ProviderSpec, StreamChunk, Usage, parse_retry_after

_EFFORT = {"easy": "low", "medium": "medium", "hard": "high"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _status_error(exc: anthropic.APIStatusError) -> ProviderError:
    headers = getattr(exc.response, "headers", None)
    return ProviderError.from_status(exc.status_code, str(getattr(exc, "message", exc))[:300], parse_retry_after(headers))


class AnthropicAdapter(ProviderAdapter):
    kind = "anthropic"

    def __init__(self, spec: ProviderSpec):
        self.spec = spec
        self._clients: dict[str, anthropic.AsyncAnthropic] = {}

    def _client(self, api_key: str | None) -> anthropic.AsyncAnthropic:
        key = api_key or ""
        client = self._clients.get(key)
        if client is None:
            client = anthropic.AsyncAnthropic(
                api_key=api_key,
                max_retries=0,
                timeout=anthropic.Timeout(600.0, connect=10.0),
            )
            self._clients[key] = client
        return client

    @staticmethod
    def _messages(req: GenerateRequest) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for m in req.messages:
            text = m.get("content") or ""
            images = m.get("images") or []
            if images and m["role"] == "user":
                # Images first, then the text that refers to them (the order Anthropic recommends).
                blocks: list[dict[str, Any]] = [
                    {"type": "image", "source": {"type": "base64", "media_type": img["mime"], "data": img["data"]}}
                    for img in images
                ]
                if text:
                    blocks.append({"type": "text", "text": text})
                messages.append({"role": "user", "content": blocks})
            elif text:
                messages.append({"role": m["role"], "content": text})
        if not messages or messages[0]["role"] != "user":
            messages.insert(0, {"role": "user", "content": "(conversation start)"})
        return messages

    async def generate(self, model: ModelSpec, req: GenerateRequest, api_key: str | None) -> AsyncIterator[StreamChunk]:
        client = self._client(api_key)
        kwargs: dict[str, Any] = {
            "model": model.api_name,
            "max_tokens": max(1024, min(req.max_tokens, model.max_output)),
            "messages": self._messages(req),
            "cache_control": {"type": "ephemeral"},  # automatic prompt caching for multi-turn chats
        }
        if req.system:
            kwargs["system"] = req.system
        if model.params.get("adaptive_thinking"):
            kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}
        if model.params.get("effort"):
            kwargs["output_config"] = {"effort": _EFFORT.get(req.difficulty, "medium")}

        try:
            if model.params.get("server_fallbacks"):
                manager = client.beta.messages.stream(betas=[_FALLBACK_BETA], fallbacks="default", **kwargs)
            else:
                manager = client.messages.stream(**kwargs)
            async with manager as stream:
                async for event in stream:
                    if event.type != "content_block_delta":
                        continue
                    delta = event.delta
                    if delta.type == "text_delta" and delta.text:
                        yield StreamChunk(text=delta.text)
                    elif delta.type == "thinking_delta" and getattr(delta, "thinking", ""):
                        yield StreamChunk(thinking=delta.thinking)
                final = await stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise _status_error(exc) from exc
        except anthropic.PermissionDeniedError as exc:
            raise _status_error(exc) from exc
        except anthropic.NotFoundError as exc:
            raise _status_error(exc) from exc
        except anthropic.RateLimitError as exc:
            raise _status_error(exc) from exc
        except anthropic.BadRequestError as exc:
            raise _status_error(exc) from exc
        except anthropic.APIStatusError as exc:  # 402, 5xx/529 overloaded, or an error event mid-stream
            raise _status_error(exc) from exc
        except anthropic.APITimeoutError as exc:
            raise ProviderError("timeout", "Anthropic request timed out") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("network", "Could not reach Anthropic") from exc

        u = final.usage
        usage = Usage(
            input_tokens=int(getattr(u, "input_tokens", 0) or 0),
            output_tokens=int(getattr(u, "output_tokens", 0) or 0),
            cache_read_tokens=int(getattr(u, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(u, "cache_creation_input_tokens", 0) or 0),
        )
        stop = final.stop_reason
        finish = "refusal" if stop == "refusal" else ("length" if stop == "max_tokens" else "stop")
        yield StreamChunk(usage=usage, finish_reason=finish)

    async def health_check(self, api_key: str | None) -> tuple[bool, str]:
        try:
            await self._client(api_key).models.list(limit=1)
            return True, "ok"
        except anthropic.AuthenticationError:
            return False, "key rejected (401)"
        except anthropic.PermissionDeniedError:
            return False, "key rejected (403)"
        except anthropic.APIStatusError as exc:
            return exc.status_code < 500, f"status {exc.status_code}"
        except anthropic.APIConnectionError:
            return False, "unreachable"

    async def list_models(self, api_key: str | None) -> list[dict[str, Any]]:
        try:
            page = await self._client(api_key).models.list(limit=100)
            return [{"id": m.id, "display_name": getattr(m, "display_name", m.id)} for m in page.data]
        except anthropic.APIStatusError as exc:
            raise _status_error(exc) from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("network", "Could not reach Anthropic") from exc
