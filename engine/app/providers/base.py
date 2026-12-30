"""Provider-neutral types shared by every adapter.

Every provider (OpenAI-compatible, Anthropic, Ollama, simulators, ...) is normalised
to the same request and stream format, so the router and executor never care who is
behind a model. Adding a provider means one adapter class or one catalog entry.
"""
from __future__ import annotations

import abc
import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any

TASK_TYPES: tuple[str, ...] = (
    "chat", "website_build", "code", "debug", "image", "video", "audio",
    "research", "data_analysis", "document", "translation", "other",
)
TEXT_TASKS: tuple[str, ...] = tuple(t for t in TASK_TYPES if t not in {"image", "video", "audio"})


@dataclass
class ModelSpec:
    id: str  # globally unique: "<provider>/<api name>"
    provider_id: str
    api_name: str
    display_name: str
    quality: dict[str, float]  # prior quality per task type, 0..1
    price_in: float = 0.0  # USD per 1M input tokens
    price_out: float = 0.0  # USD per 1M output tokens
    context_window: int = 128_000
    max_output: int = 8_192
    speed_tps: float = 60.0  # typical output tokens / second
    ttft_ms: int = 800  # typical time to first token
    tier: str = "free"  # free | premium | frontier  (which plans may use it)
    capabilities: frozenset[str] = frozenset({"text"})
    params: dict[str, Any] = field(default_factory=dict)  # adapter-specific switches
    image_price: float = 0.0  # USD per generated image
    description: str = ""
    is_mock: bool = False
    is_local: bool = False
    discovered: bool = False

    def q(self, task: str) -> float:
        return self.quality.get(task, self.quality.get("other", self.quality.get("chat", 0.5)))

    def cost(self, input_tokens: int, output_tokens: int, images: int = 0) -> float:
        return (input_tokens * self.price_in + output_tokens * self.price_out) / 1_000_000 + images * self.image_price

    @property
    def is_free(self) -> bool:
        """Costs nothing on a cloud host (OpenRouter's ':free' models): it keeps working on a key that's
        out of credit."""
        return not (self.is_local or self.is_mock) and self.price_in == 0 and self.price_out == 0 and self.image_price == 0

    def public(self, provider_name: str = "") -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.display_name,
            "provider_id": self.provider_id,
            "provider": provider_name or self.provider_id,
            "tier": self.tier,
            "capabilities": sorted(self.capabilities),
            "description": self.description,
            "is_mock": self.is_mock,
            "is_local": self.is_local,
            "context_window": self.context_window,
            "price_in": self.price_in,
            "price_out": self.price_out,
        }


@dataclass
class ProviderSpec:
    id: str
    name: str
    kind: str  # openai_compat | anthropic | ollama | mock
    base_url: str = ""
    env_keys: tuple[str, ...] = ()  # env var names holding one key or a comma-separated pool
    models: list[ModelSpec] = field(default_factory=list)
    requires_key: bool = True
    discover: bool = False  # ask the provider which models this account can use
    aggregator: bool = False
    headers: dict[str, str] = field(default_factory=dict)
    stream_usage: bool = True  # send stream_options.include_usage
    is_mock: bool = False
    is_local: bool = False
    website: str = ""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def billable_input(self) -> float:
        # Prompt-cache reads are ~0.1x and writes ~1.25x the input price.
        return self.input_tokens + 0.1 * self.cache_read_tokens + 1.25 * self.cache_write_tokens


@dataclass
class StreamChunk:
    text: str = ""
    thinking: str = ""  # reasoning summary, when the provider exposes one
    usage: Usage | None = None
    finish_reason: str | None = None  # stop | length | refusal | ...


@dataclass
class GenerateRequest:
    messages: list[dict[str, Any]]  # [{"role": "user"|"assistant", "content": str}]
    system: str | None = None
    max_tokens: int = 4_096
    temperature: float | None = None
    difficulty: str = "medium"  # adapters map this to their own effort knob
    intent: str = "chat"
    role: str = "main"  # main | planner | copywriter | designer | coder | ...
    metadata: dict[str, Any] = field(default_factory=dict)  # hints for simulators


@dataclass
class ImageResult:
    data: bytes
    mime: str = "image/png"


# Error kinds that mean "this key" vs "this provider" is the problem. The others concern one model only.
KEY_LEVEL = {"auth", "payment", "forbidden", "rate_limit"}
PROVIDER_LEVEL = {"server", "timeout", "network"}

MODEL_PAUSE_S = {"model_quota": 3600.0, "model_busy": 180.0}  # how long that one model is skipped

FRIENDLY_REASON = {
    "auth": "its API key was rejected",
    "payment": "its account ran out of quota",
    "unaffordable": "it costs more than the credit left on its account",
    "model_quota": "its free limit is used up",
    "model_busy": "it is overloaded right now",
    "empty": "it sent an empty answer",
    "forbidden": "access was denied",
    "rate_limit": "it hit a rate limit",
    "server": "the provider had an outage",
    "timeout": "it took too long to answer",
    "network": "the connection dropped",
    "bad_request": "it couldn't take this request",
    "not_found": "the model isn't available",
    "unknown": "it returned an error",
    "slow": "it was slow to start",
}

PREDICATE = {
    "auth": "had its API key rejected",
    "payment": "is out of credit on its account",
    "unaffordable": "costs more than the credit left on its account",
    "model_quota": "used up its free limit",
    "model_busy": "is overloaded right now",
    "empty": "sent an empty answer",
    "forbidden": "was denied access",
    "rate_limit": "hit a rate limit",
    "server": "had an outage",
    "timeout": "took too long to answer",
    "network": "lost the connection",
    "bad_request": "couldn't take this request",
    "not_found": "isn't available",
    "unknown": "returned an error",
    "slow": "was slow to start",
}

# OpenRouter: "...requires more credits, or fewer max_tokens. You requested up to 12000 tokens, but can only
# afford 9100". The account still has money, just not enough for this model: cheaper ones work.
_AFFORD = re.compile(r"can only afford (\d+)", re.I)

_BILLING = re.compile(
    r"credit balance is too low|insufficient[_ ]quota|exceeded your current quota|billing details|"
    r"payment required|out of credits|insufficient (?:credits|balance|funds)|purchase credits|"
    r"no credits remaining|add credits|(?:need|requires?) (?:a )?positive balance|need a subscription|payment method is required",
    re.I,
)


class ProviderError(Exception):
    """Normalised provider failure. `kind` drives failover decisions."""

    def __init__(self, kind: str, message: str = "", *, status: int | None = None, retry_after: float | None = None):
        super().__init__(message or kind)
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.message = (message or kind)[:300]

    @property
    def affordable_tokens(self) -> int | None:
        match = _AFFORD.search(self.message) if self.kind == "unaffordable" else None
        return int(match.group(1)) if match else None

    @property
    def key_scoped(self) -> bool:
        return self.kind in KEY_LEVEL

    @property
    def provider_scoped(self) -> bool:
        return self.kind in PROVIDER_LEVEL

    @property
    def friendly(self) -> str:
        return FRIENDLY_REASON.get(self.kind, FRIENDLY_REASON["unknown"])

    @property
    def predicate(self) -> str:
        """For sentences that start with the model's name: "Claude Haiku hit a rate limit"."""
        return PREDICATE.get(self.kind, PREDICATE["unknown"])

    @classmethod
    def from_status(cls, status: int, message: str = "", retry_after: float | None = None) -> "ProviderError":
        if status == 401:
            kind = "auth"
        elif status == 402 and (afford := _AFFORD.search(message or "")) and int(afford.group(1)) > 0:
            kind = "unaffordable"
        elif status == 402 or (status in (400, 403, 429) and _BILLING.search(message or "")):
            # Anthropic answers 400 "credit balance is too low", OpenAI 429 "insufficient_quota":
            # the account needs money, so retrying the key is pointless until someone tops it up.
            kind = "payment"
        elif status == 403:
            kind = "forbidden"
        elif status == 404:
            kind = "not_found"
        elif status == 408:
            kind = "timeout"
        elif status == 429:
            kind = "rate_limit"
        elif status in (400, 409, 413, 422):
            kind = "bad_request"
        elif status >= 500 or status < 400:  # < 400: error event inside a 200 stream
            kind = "server"
        else:
            kind = "unknown"
        return cls(kind, message, status=status, retry_after=retry_after)


def parse_retry_after(headers: Mapping[str, str] | None) -> float | None:
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


class ProviderAdapter(abc.ABC):
    """One adapter per provider *kind*. `generate` must be an async generator."""

    kind: str = "base"

    @abc.abstractmethod
    def generate(self, model: ModelSpec, req: GenerateRequest, api_key: str | None) -> AsyncIterator[StreamChunk]:
        """Stream a completion. Raise ProviderError on failure."""

    async def health_check(self, api_key: str | None) -> tuple[bool, str]:
        return True, "ok"

    async def list_models(self, api_key: str | None) -> list[dict[str, Any]]:
        return []

    async def generate_image(self, model: ModelSpec, prompt: str, api_key: str | None) -> ImageResult:
        raise ProviderError("bad_request", "image generation not supported by this provider")
