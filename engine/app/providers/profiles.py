"""Quality/speed priors for models found through discovery (aggregators, custom servers).

When an aggregator such as OpenRouter lists 300 models, we register the ones that
match a known family below, so one key can add dozens of models safely. A custom
server an admin added gets every chat model it lists (see `for_server`).
"""
from __future__ import annotations

import re
from typing import Any

from .base import ModelSpec, ProviderSpec
from .catalog import q

# Things that are not chat models. (`turbo-instruct` is OpenAI's old completions-only model;
# the many open "...-Instruct" chat models are fine.)
_EXCLUDE = re.compile(
    r"(embed|whisper|tts|audio|realtime|moderation|transcri|dall-e|davinci|babbage|guard|rerank|reward|"
    r"search-preview|computer-use|image|vision-preview|turbo-instruct|clip|bge|e5-|nomic|"
    r"[-:_]batch\b|^~|:tee\b|multi-agent)",  # batch-only versions answer hours later; "~x-latest" and ":tee" are duplicates
    re.I,
)

# (pattern, profile). First match wins - order from most to least specific.
_PROFILES: list[tuple[re.Pattern[str], dict[str, Any]]] = [
    (re.compile(p, re.I), prof)
    for p, prof in [
        (r"claude.*fable", dict(q=0.98, code=0.98, tier="frontier", tps=45, ttft=4000, caps=("reasoning",))),
        (r"claude.*opus", dict(q=0.95, code=0.96, tier="premium", tps=60, ttft=2500, caps=("reasoning",))),
        (r"claude.*sonnet", dict(q=0.92, code=0.94, tier="premium", tps=80, ttft=1500)),
        (r"claude.*haiku", dict(q=0.83, code=0.84, tps=150, ttft=600, caps=("fast",))),
        (r"gpt-6.*astra", dict(q=0.98, code=0.98, tier="frontier", tps=50, ttft=4000, caps=("reasoning",))),
        (r"gpt-6.*luna", dict(q=0.84, code=0.85, tps=150, ttft=900, caps=("fast", "cheap"))),
        (r"gpt-6.*terra", dict(q=0.9, code=0.91, tier="premium", tps=90, ttft=1800, caps=("reasoning",))),
        (r"gpt-6", dict(q=0.94, code=0.95, tier="premium", tps=70, ttft=2500, caps=("reasoning",))),
        (r"gpt-5.*nano", dict(q=0.74, tps=140, ttft=900, caps=("fast", "cheap"))),
        (r"gpt-5.*mini", dict(q=0.85, code=0.87, tps=95, ttft=1400)),
        (r"gpt-5", dict(q=0.92, code=0.94, tier="premium", tps=70, ttft=2500, caps=("reasoning",))),
        (r"gpt-4\.1.*nano", dict(q=0.7, tps=150, ttft=400, caps=("fast", "cheap"))),
        (r"gpt-4\.1.*mini", dict(q=0.8, tps=110, ttft=500)),
        (r"gpt-4\.1", dict(q=0.86, code=0.87, tier="premium", tps=80, ttft=600)),
        (r"gpt-4o-mini", dict(q=0.72, tps=90, ttft=450, caps=("fast", "cheap"))),
        (r"gpt-4o", dict(q=0.84, tier="premium", tps=80, ttft=500)),
        (r"\bo[34](-mini)?\b", dict(q=0.88, code=0.9, tier="premium", tps=60, ttft=5000, caps=("reasoning",))),
        (r"gpt-oss-120b", dict(q=0.87, code=0.87, tps=300, ttft=400)),
        (r"gpt-oss-20b", dict(q=0.74, tps=400, ttft=300, caps=("fast", "cheap"))),
        (r"gemini-4-(carbon|argon)", dict(q=0.95, code=0.95, tier="premium", tps=70, ttft=3500, caps=("reasoning", "long_context"))),
        (r"gemini-4-neon", dict(q=0.92, code=0.93, tier="premium", tps=110, ttft=2500, caps=("reasoning", "long_context"))),
        (r"gemini-4-hydrogen", dict(q=0.88, code=0.88, tps=150, ttft=1500, caps=("fast", "long_context"))),
        (r"gemini.*pro", dict(q=0.91, research=0.92, tier="premium", tps=85, ttft=3500, caps=("long_context",))),
        (r"gemini.*flash-lite", dict(q=0.75, tps=250, ttft=500, caps=("fast", "cheap", "long_context"))),
        (r"gemini.*flash", dict(q=0.84, tps=180, ttft=1100, caps=("fast", "long_context"))),
        (r"gemma-?4.*31b", dict(q=0.79, tps=60, ttft=1200)),
        (r"gemma", dict(q=0.66, tps=120, ttft=500)),
        (r"grok.*code", dict(q=0.78, code=0.88, tps=150, ttft=800)),
        (r"grok-4", dict(q=0.92, tier="premium", tps=60, ttft=4000, caps=("reasoning",))),
        (r"grok-3-mini", dict(q=0.8, tps=120, ttft=1500)),
        (r"deepseek.*(r1|reasoner)", dict(q=0.9, code=0.9, tps=50, ttft=6000, caps=("reasoning",))),
        (r"deepseek.*coder", dict(q=0.78, code=0.87, tps=60, ttft=1200)),
        (r"deepseek.*(v[4-9].*pro|pro)", dict(q=0.9, code=0.9, tps=50, ttft=2500, caps=("reasoning",))),
        (r"deepseek.*flash", dict(q=0.84, code=0.85, tps=110, ttft=1200)),
        (r"deepseek", dict(q=0.86, code=0.87, tps=60, ttft=1500)),
        (r"qwq|qvq", dict(q=0.84, code=0.84, tps=60, ttft=4000, caps=("reasoning",))),
        (r"qwen.*coder", dict(q=0.78, code=0.88, website_build=0.84, tps=80, ttft=900)),
        (r"qwen.*(235b|480b|max)", dict(q=0.88, code=0.88, tier="premium", tps=60, ttft=1500)),
        (r"qwen.*plus", dict(q=0.83, tps=70, ttft=900)),
        (r"qwen.*(30b|32b|72b)", dict(q=0.82, code=0.82, tps=90, ttft=800)),
        (r"qwen", dict(q=0.7, tps=120, ttft=600)),
        # Lightning is a small model (3B of 30B active), Super about 12B of 120B: rated like Ultra, they built whole sites badly.
        (r"nemotron.*(nano|mini|lightning)", dict(q=0.66, tps=200, ttft=400, caps=("fast", "cheap"))),
        (r"nemotron.*super", dict(q=0.8, code=0.8, tps=80, ttft=1500)),
        (r"nemotron", dict(q=0.87, code=0.86, tps=80, ttft=1500)),
        (r"intellect-4", dict(q=0.84, code=0.86, tps=80, ttft=2500, caps=("reasoning",))),
        (r"particle-1", dict(q=0.84, code=0.86, tps=90, ttft=2500, caps=("reasoning",))),
        (r"llama.*(405b|maverick)", dict(q=0.84, tps=80, ttft=900)),
        (r"llama.*70b", dict(q=0.74, code=0.66, tps=150, ttft=600)),
        (r"llama.*(8b|scout|3b)", dict(q=0.64, tps=300, ttft=300, caps=("fast", "cheap"))),
        (r"mistral.*large", dict(q=0.86, translation=0.9, tier="premium", tps=70, ttft=900)),
        (r"codestral|devstral", dict(q=0.72, code=0.86, tps=150, ttft=500)),
        (r"mistral.*(small|medium)|ministral", dict(q=0.74, translation=0.82, tps=150, ttft=500)),
        (r"mixtral", dict(q=0.7, tps=120, ttft=500)),
        (r"moonshot-v1", dict(q=0.72, tps=80, ttft=900)),
        (r"kimi.*thinking", dict(q=0.9, code=0.88, tps=50, ttft=4000, caps=("reasoning",))),
        (r"kimi|moonshot", dict(q=0.86, code=0.86, tps=80, ttft=1200)),
        (r"glm.*flash", dict(q=0.82, code=0.83, tps=130, ttft=900)),
        (r"glm-?5", dict(q=0.89, code=0.9, tps=70, ttft=1500, caps=("reasoning",))),
        (r"glm", dict(q=0.84, code=0.84, tps=80, ttft=1200)),
        (r"minimax-?m.*flash", dict(q=0.82, code=0.83, tps=130, ttft=1200)),
        (r"minimax-?m\d", dict(q=0.87, code=0.88, tps=90, ttft=1800, caps=("reasoning",))),
        (r"command-a.*reason", dict(q=0.86, research=0.88, tier="premium", tps=60, ttft=3000, caps=("reasoning",))),
        (r"command-a", dict(q=0.84, research=0.86, translation=0.88, tier="premium", tps=75, ttft=900)),
        (r"command-r-?plus|command-r\+", dict(q=0.78, research=0.82, tps=60, ttft=900)),
        (r"command-r", dict(q=0.68, tps=150, ttft=400, caps=("fast", "cheap"))),
        (r"phi-?4", dict(q=0.72, tps=100, ttft=500)),
        (r"sonar-pro", dict(q=0.78, research=0.93, tier="premium", tps=90, ttft=2000, caps=("search",))),
        (r"sonar", dict(q=0.7, research=0.88, tps=120, ttft=1500, caps=("search",))),
    ]
]

# Name markers of models that read images (used when the provider's /models says nothing about it).
_VISION = re.compile(
    r"(vision|[-_/.]vl\b|llava|pixtral|qvq|omni|gpt-4o|gpt-4\.1|gpt-[56]|\bo[34](-mini)?\b|claude|gemini|"
    r"llama-4|maverick|scout|grok-4|glm-4(\.\d+)?v\b)",
    re.I,
)

# Image, video, speech and music models a custom server may list next to its chat models.
_NOT_CHAT = re.compile(
    r"(flux|stable-diffusion|sdxl|\bsd-?3|kolors|playground-v|recraft|ideogram|imagen|seedream|kokoro|orpheus|"
    r"\bbark\b|musicgen|xtts|parler|wan-?2|hunyuan-?video|ltx-?video|mochi|cogvideo|seedance|\bveo|\bsora)",
    re.I,
)
_NOT_CHAT_TYPES = {"image", "images", "embedding", "embeddings", "rerank", "moderation", "audio", "tts", "stt",
                   "transcription", "video", "classify", "classification"}
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*([bm])\b", re.I)
_OVERRIDES = ("code", "research", "translation", "website_build", "data_analysis")


def match(model_name: str) -> dict[str, Any] | None:
    if _EXCLUDE.search(model_name):
        return None
    for pattern, profile in _PROFILES:
        if pattern.search(model_name):
            return profile
    return None


def _architecture(item: dict[str, Any]) -> dict[str, Any]:
    arch = item.get("architecture")
    return arch if isinstance(arch, dict) else {}


def accepts_images(model_name: str, item: dict[str, Any] | None = None) -> bool:
    """Whether a listed model reads images: the provider's own metadata when it has any
    (OpenRouter, Hugging Face), otherwise the model's name."""
    item = item or {}
    arch = _architecture(item)
    modalities = arch.get("input_modalities", item.get("input_modalities"))
    if isinstance(modalities, list) and modalities:
        return "image" in modalities
    modality = str(arch.get("modality") or "")
    if "->" in modality:  # older OpenRouter form: "text+image->text"
        return "image" in modality.split("->", 1)[0]
    return bool(_VISION.search(model_name))


def is_chat_model(model_name: str, item: dict[str, Any] | None = None) -> bool:
    """For servers whose models we don't know: skip what clearly isn't a chat model."""
    item = item or {}
    if _EXCLUDE.search(model_name) or _NOT_CHAT.search(model_name):
        return False
    if str(item.get("type") or "").lower() in _NOT_CHAT_TYPES:
        return False
    outputs = _architecture(item).get("output_modalities")
    return not (isinstance(outputs, list) and outputs and "text" not in outputs)


def fallback(model_name: str, local: bool = False) -> dict[str, Any]:
    """Priors for a model no family above knows: modest, so well-known models win ties until
    real success and latency numbers come in."""
    size = _SIZE.search(model_name)
    base = local_quality(size.group(0)) if size else (0.62 if local else 0.7)
    return dict(q=base, tps=30 if local else 60, ttft=3000 if local else 1200)


def for_server(model_name: str, item: dict[str, Any] | None, local: bool) -> dict[str, Any] | None:
    """Priors for a model on a custom server: its family's when known, modest ones for any other
    chat model. On this machine the size in the name caps the score (a 7B coder isn't the hosted 480B)."""
    profile = match(model_name)
    if profile is None:
        if not is_chat_model(model_name, item):
            return None
        profile = fallback(model_name, local)
    if not local:
        return profile
    size = _SIZE.search(model_name)
    cap = local_quality(size.group(0)) if size else 0.66
    capped = {k: v for k, v in profile.items() if k not in ("tier", "q", *_OVERRIDES)}
    capped["q"] = min(profile["q"], cap)
    capped.update({k: round(min(profile[k], cap + 0.04), 3) for k in _OVERRIDES if k in profile})
    capped.update(tps=min(float(profile.get("tps", 30)), 40.0), ttft=max(int(profile.get("ttft", 3000)), 3000))
    return capped


_SPELLING = {
    "glm": "GLM", "gpt": "GPT", "oss": "OSS", "ai": "AI", "vl": "VL", "it": "IT", "moe": "MoE",
    "deepseek": "DeepSeek", "minimax": "MiniMax", "llama": "Llama", "qwen": "Qwen", "qwq": "QwQ",
    "openai": "OpenAI", "mistralai": "Mistral AI", "nvidia": "NVIDIA", "ibm": "IBM", "lfm": "LFM",
}
_SIZE_WORD = re.compile(r"^(?:[a-z]?\d+(?:\.\d+)?[bmk]|[a-z]\d+)$", re.IGNORECASE)


def _pretty(name: str) -> str:
    """Turn a model id into a readable name: glm-5.3:free -> GLM 5.3 Free, gpt-oss-120b -> GPT OSS 120B."""
    base = name.split("/")[-1].replace(":", " ").replace("-", " ").replace("_", " ")
    words = []
    for w in base.split():
        low = w.lower()
        if low in _SPELLING:
            words.append(_SPELLING[low])
        elif _SIZE_WORD.match(w) or (len(w) <= 3 and any(c.isdigit() for c in w)):
            words.append(w.upper())
        else:
            words.append(w[:1].upper() + w[1:])
    return " ".join(words)[:60]


def _context(item: dict[str, Any], default: int) -> int:
    for field in ("context_length", "context_window", "max_model_len"):
        try:
            value = int(item.get(field) or 0)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return default


def build_discovered(provider: ProviderSpec, item: dict[str, Any], profile: dict[str, Any]) -> ModelSpec:
    """Turn a /models entry into a ModelSpec using the matched profile."""
    api_name = str(item["id"])
    local = provider.is_local
    price_in = price_out = 0.0
    pricing = item.get("pricing") or {}
    try:  # OpenRouter returns USD per token as strings (negative = varies per request)
        price_in = max(0.0, float(pricing.get("prompt", 0)) * 1_000_000)
        price_out = max(0.0, float(pricing.get("completion", 0)) * 1_000_000)
    except (TypeError, ValueError, AttributeError):
        pass
    # A price of 0 usually means "not listed", except for OpenRouter's own free models, which say so.
    listed_free = (not price_in and not price_out and isinstance(pricing, dict)
                   and (api_name.endswith(":free") or (provider.id == "openrouter" and "prompt" in pricing
                                                      and str(pricing.get("prompt")).strip() in ("0", "0.0"))))
    if local:  # runs on this machine: nothing to pay per token
        price_in = price_out = 0.0
    elif not price_in and not price_out and not listed_free:  # unknown: assume mid-range, the router stays conservative
        price_in, price_out = (2.0, 8.0) if profile.get("tier") == "premium" else (0.4, 1.2)
    overrides = {k: v for k, v in profile.items() if k in _OVERRIDES}
    caps = {"text", "code", *profile.get("caps", ())}
    if accepts_images(api_name, item):
        caps.add("vision")
    if "reasoning" in (item.get("supported_parameters") or []):  # OpenRouter says which models think first
        caps.add("reasoning")
    if local:
        caps.add("local")
    if price_out <= 1.0:
        caps.add("cheap")
    tier = "free" if local else profile.get("tier", "free")
    if price_out >= 30:
        tier = "frontier"
    context = _context(item, 32_768 if local else 128_000)
    return ModelSpec(
        id=f"{provider.id}/{api_name}",
        provider_id=provider.id,
        api_name=api_name,
        display_name=f"{_pretty(api_name)} ({provider.name})" if provider.aggregator else _pretty(api_name),
        quality=q(profile["q"], **overrides),
        price_in=round(price_in, 4),
        price_out=round(price_out, 4),
        context_window=context,
        max_output=min(32_000, max(4_096, context // 4)),
        speed_tps=float(profile.get("tps", 80)),
        ttft_ms=int(profile.get("ttft", 900)),
        tier=tier,
        capabilities=frozenset(caps),
        description="Runs on your own server" if local else "Discovered from your account",
        is_local=local,
        discovered=True,
    )


def local_quality(parameter_size: str) -> float:
    """Rough quality prior for a local model from its parameter count (e.g. '4.0B')."""
    match_ = re.search(r"([\d.]+)\s*([bm])", parameter_size or "", re.I)
    if not match_:
        return 0.62
    size = float(match_.group(1)) / (1000 if match_.group(2).lower() == "m" else 1)
    if size >= 60:
        return 0.82
    if size >= 25:
        return 0.78
    if size >= 12:
        return 0.72
    if size >= 6:
        return 0.67
    if size >= 3:
        return 0.62
    return 0.52
