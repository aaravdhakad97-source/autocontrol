"""Provider Registry catalog.

Each entry = one provider: how to reach it, which env var(s) hold its key(s), and
curated models with *prior* quality scores per task (0..1), prices (USD per 1M
tokens), speed and plan tier. Priors are starting points: the router also uses live
reliability/latency, and providers with `discover=True` are asked which models the
account can really use (models the account cannot see are hidden automatically).

Prices and quality are approximate - verify against each provider's pricing page
before launch. To add a provider: add one ProviderSpec here (OpenAI-compatible APIs
need no code at all) and put its key in .env. Any other OpenAI-compatible server can be
added from Admin → Providers without touching code (see custom.py).
"""
from __future__ import annotations

from .base import ModelSpec, ProviderSpec

_TEXT_TASKS = ("chat", "website_build", "code", "debug", "research", "data_analysis", "document", "translation", "other")


def q(base: float, **overrides: float) -> dict[str, float]:
    """Quality profile: `base` for every text task, with per-task overrides."""
    profile = {task: base for task in _TEXT_TASKS}
    profile.update(overrides)
    return {k: round(min(0.99, max(0.0, v)), 3) for k, v in profile.items()}


def M(
    provider: str,
    api_name: str,
    name: str,
    quality: dict[str, float],
    price_in: float,
    price_out: float,
    *,
    ctx: int = 128_000,
    out: int = 8_192,
    tps: float = 80,
    ttft: int = 800,
    tier: str = "free",
    caps: tuple[str, ...] = ("text", "code"),
    params: dict | None = None,
    image_price: float = 0.0,
    desc: str = "",
    mock: bool = False,
) -> ModelSpec:
    return ModelSpec(
        id=f"{provider}/{api_name}",
        provider_id=provider,
        api_name=api_name,
        display_name=name,
        quality=quality,
        price_in=price_in,
        price_out=price_out,
        context_window=ctx,
        max_output=out,
        speed_tps=tps,
        ttft_ms=ttft,
        tier=tier,
        capabilities=frozenset(caps),
        params=params or {},
        image_price=image_price,
        description=desc,
        is_mock=mock,
    )


# OpenAI GPT-5 family: max_completion_tokens, fixed temperature, reasoning effort knob.
_GPT5 = {"max_tokens_param": "max_completion_tokens", "no_temperature": True,
         "reasoning_effort": {"easy": "minimal", "medium": "low", "hard": "medium"}}
# Claude 5.x: adaptive thinking (summaries streamed to the UI), effort per difficulty.
_CLAUDE = {"adaptive_thinking": True, "effort": True}
_CLAUDE_FALLBACK = {**_CLAUDE, "server_fallbacks": True}

OPENAI = ProviderSpec(
    id="openai", name="OpenAI", kind="openai_compat", base_url="https://api.openai.com/v1",
    env_keys=("OPENAI_API_KEY", "OPENAI_API_KEYS"), discover=True, website="https://platform.openai.com",
    models=[
        M("openai", "gpt-5", "GPT-5", q(0.92, code=0.94, website_build=0.92, debug=0.93, research=0.9), 1.25, 10.0,
          ctx=400_000, out=128_000, tps=70, ttft=2500, tier="premium",
          caps=("text", "code", "reasoning", "vision", "long_context"), params=_GPT5, desc="Deep reasoning and complex code"),
        M("openai", "gpt-5-mini", "GPT-5 mini", q(0.85, code=0.87, debug=0.86), 0.25, 2.0,
          ctx=400_000, out=128_000, tps=95, ttft=1400, caps=("text", "code", "vision", "cheap"), params=_GPT5,
          desc="Balanced quality and cost"),
        M("openai", "gpt-5-nano", "GPT-5 nano", q(0.74), 0.05, 0.40, ctx=400_000, out=128_000, tps=140, ttft=900,
          caps=("text", "code", "fast", "cheap"), params=_GPT5, desc="Ultra-cheap quick answers"),
        M("openai", "gpt-4o-mini", "GPT-4o mini", q(0.72, code=0.7), 0.15, 0.60, out=16_384, tps=90, ttft=450,
          caps=("text", "code", "fast", "cheap", "vision"), desc="Fast, low-cost generalist"),
        M("openai", "gpt-image-1", "GPT Image", {"image": 0.92}, 5.0, 40.0, caps=("image_gen",),
          params={"image_quality": "medium"}, image_price=0.042, desc="Images from text"),
    ],
)

ANTHROPIC = ProviderSpec(
    id="anthropic", name="Anthropic", kind="anthropic", base_url="https://api.anthropic.com",
    env_keys=("ANTHROPIC_API_KEY", "ANTHROPIC_API_KEYS"), discover=True, website="https://platform.claude.com",
    models=[
        M("anthropic", "claude-opus-5-5", "Claude Opus 5.5",
          q(0.96, code=0.97, website_build=0.96, debug=0.96, document=0.96), 4.0, 20.0,
          ctx=1_000_000, out=128_000, tps=60, ttft=2500, tier="premium",
          caps=("text", "code", "reasoning", "vision", "long_context"), params=_CLAUDE_FALLBACK,
          desc="Top-tier reasoning, writing and code"),
        M("anthropic", "claude-sonnet-5-5", "Claude Sonnet 5.5",
          q(0.93, code=0.95, website_build=0.94, debug=0.94), 2.0, 10.0,
          ctx=1_000_000, out=128_000, tps=80, ttft=1500, tier="premium",
          caps=("text", "code", "reasoning", "vision", "long_context"), params=_CLAUDE_FALLBACK,
          desc="Fast, capable everyday coding and agents"),
        M("anthropic", "claude-haiku-5-5", "Claude Haiku 5.5", q(0.84, code=0.85), 0.10, 0.50,
          ctx=1_000_000, out=128_000, tps=150, ttft=600,
          caps=("text", "code", "fast", "cheap", "vision", "long_context"), params=_CLAUDE,
          desc="Quick, affordable answers"),
        M("anthropic", "claude-fable-5-2", "Claude Fable 5.2",
          q(0.98, code=0.98, website_build=0.97, debug=0.98), 8.0, 40.0,
          ctx=1_000_000, out=128_000, tps=45, ttft=4000, tier="frontier",
          caps=("text", "code", "reasoning", "vision", "long_context"), params=_CLAUDE_FALLBACK,
          desc="Most capable model for the hardest problems"),
    ],
)

GOOGLE = ProviderSpec(
    id="google", name="Google Gemini", kind="openai_compat",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai",
    env_keys=("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEYS"), discover=True, website="https://aistudio.google.com",
    models=[
        M("google", "gemini-2.5-pro", "Gemini 2.5 Pro",
          q(0.91, research=0.92, data_analysis=0.92, code=0.9, website_build=0.9), 1.25, 10.0,
          ctx=1_048_576, out=65_536, tps=85, ttft=3500, tier="premium",
          caps=("text", "code", "reasoning", "vision", "long_context"), desc="Long-context analysis and reasoning"),
        M("google", "gemini-2.5-flash", "Gemini 2.5 Flash", q(0.84, data_analysis=0.85), 0.30, 2.50,
          ctx=1_048_576, out=65_536, tps=180, ttft=1100,
          caps=("text", "code", "fast", "vision", "long_context", "cheap"), desc="Fast all-rounder with huge context"),
        M("google", "gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite", q(0.75), 0.10, 0.40,
          ctx=1_048_576, out=65_536, tps=250, ttft=500, caps=("text", "fast", "cheap", "long_context"),
          desc="Cheapest high-speed option"),
    ],
)

GROQ = ProviderSpec(
    id="groq", name="Groq", kind="openai_compat", base_url="https://api.groq.com/openai/v1",
    env_keys=("GROQ_API_KEY", "GROQ_API_KEYS"), discover=True, website="https://console.groq.com",
    models=[
        M("groq", "llama-3.3-70b-versatile", "Llama 3.3 70B (Groq)", q(0.8, code=0.78), 0.59, 0.79,
          ctx=131_072, out=32_768, tps=280, ttft=300, caps=("text", "code", "fast"), desc="Very fast open model"),
        M("groq", "llama-3.1-8b-instant", "Llama 3.1 8B (Groq)", q(0.62), 0.05, 0.08,
          ctx=131_072, out=8_192, tps=750, ttft=200, caps=("text", "fast", "cheap"), desc="Instant, tiny tasks"),
        M("groq", "openai/gpt-oss-120b", "GPT-OSS 120B (Groq)", q(0.84, code=0.84), 0.15, 0.75,
          ctx=131_072, out=32_768, tps=500, ttft=400, caps=("text", "code", "fast", "reasoning"),
          desc="Open-weight reasoning at high speed"),
    ],
)

DEEPSEEK = ProviderSpec(
    id="deepseek", name="DeepSeek", kind="openai_compat", base_url="https://api.deepseek.com",
    env_keys=("DEEPSEEK_API_KEY", "DEEPSEEK_API_KEYS"), discover=True, website="https://platform.deepseek.com",
    models=[
        M("deepseek", "deepseek-chat", "DeepSeek Chat", q(0.86, code=0.87, website_build=0.84), 0.28, 0.42,
          out=8_192, tps=60, ttft=1500, caps=("text", "code", "cheap"), desc="Strong, low-cost coder"),
        M("deepseek", "deepseek-reasoner", "DeepSeek Reasoner", q(0.9, code=0.9, data_analysis=0.9), 0.28, 0.42,
          out=32_000, tps=50, ttft=6000, caps=("text", "code", "reasoning", "cheap"), desc="Step-by-step reasoning"),
    ],
)

MISTRAL = ProviderSpec(
    id="mistral", name="Mistral", kind="openai_compat", base_url="https://api.mistral.ai/v1",
    env_keys=("MISTRAL_API_KEY", "MISTRAL_API_KEYS"), discover=True, website="https://console.mistral.ai",
    models=[
        M("mistral", "mistral-large-latest", "Mistral Large", q(0.86, translation=0.9), 2.0, 6.0,
          out=32_000, tps=70, ttft=900, tier="premium", desc="Multilingual flagship"),
        M("mistral", "mistral-small-latest", "Mistral Small", q(0.74, translation=0.82), 0.10, 0.30,
          out=32_000, tps=150, ttft=500, caps=("text", "code", "fast", "cheap"), desc="Efficient multilingual"),
        M("mistral", "codestral-latest", "Codestral", q(0.72, code=0.86, website_build=0.8, debug=0.84), 0.30, 0.90,
          ctx=256_000, out=32_000, tps=150, ttft=500, desc="Code specialist"),
    ],
)

XAI = ProviderSpec(
    id="xai", name="xAI", kind="openai_compat", base_url="https://api.x.ai/v1",
    env_keys=("XAI_API_KEY", "XAI_API_KEYS"), discover=True, website="https://console.x.ai",
    models=[
        M("xai", "grok-4", "Grok 4", q(0.92, research=0.9), 3.0, 15.0, ctx=256_000, out=32_000, tps=60, ttft=4000,
          tier="premium", caps=("text", "code", "reasoning"), desc="Frontier reasoning"),
        M("xai", "grok-3-mini", "Grok 3 mini", q(0.8), 0.30, 0.50, ctx=131_072, out=16_000, tps=120, ttft=1500,
          caps=("text", "code", "cheap"), desc="Light reasoning, low cost"),
    ],
)

PERPLEXITY = ProviderSpec(
    id="perplexity", name="Perplexity", kind="openai_compat", base_url="https://api.perplexity.ai",
    env_keys=("PERPLEXITY_API_KEY",), website="https://www.perplexity.ai/settings/api",
    models=[
        M("perplexity", "sonar", "Sonar (web search)", q(0.7, research=0.88), 1.0, 1.0, out=8_000, tps=120, ttft=1500,
          caps=("text", "search"), desc="Live web answers with citations"),
        M("perplexity", "sonar-pro", "Sonar Pro (web search)", q(0.78, research=0.93), 3.0, 15.0, ctx=200_000,
          out=8_000, tps=90, ttft=2000, tier="premium", caps=("text", "search"), desc="Deeper cited research"),
    ],
)

# Aggregators / hosts: models are discovered from the account (one key -> many models).
OPENROUTER = ProviderSpec(
    id="openrouter", name="OpenRouter", kind="openai_compat", base_url="https://openrouter.ai/api/v1",
    env_keys=("OPENROUTER_API_KEY", "OPENROUTER_API_KEYS"), discover=True, aggregator=True,
    website="https://openrouter.ai", models=[],
)
TOGETHER = ProviderSpec(
    id="together", name="Together AI", kind="openai_compat", base_url="https://api.together.xyz/v1",
    env_keys=("TOGETHER_API_KEY",), discover=True, aggregator=True, website="https://api.together.ai", models=[],
)
FIREWORKS = ProviderSpec(
    id="fireworks", name="Fireworks AI", kind="openai_compat", base_url="https://api.fireworks.ai/inference/v1",
    env_keys=("FIREWORKS_API_KEY",), discover=True, aggregator=True, website="https://fireworks.ai", models=[],
)
CEREBRAS = ProviderSpec(
    id="cerebras", name="Cerebras", kind="openai_compat", base_url="https://api.cerebras.ai/v1",
    env_keys=("CEREBRAS_API_KEY",), discover=True, aggregator=True, website="https://cloud.cerebras.ai", models=[],
)
DEEPINFRA = ProviderSpec(
    id="deepinfra", name="DeepInfra", kind="openai_compat", base_url="https://api.deepinfra.com/v1/openai",
    env_keys=("DEEPINFRA_API_KEY",), discover=True, aggregator=True, website="https://deepinfra.com", models=[],
)
SAMBANOVA = ProviderSpec(
    id="sambanova", name="SambaNova", kind="openai_compat", base_url="https://api.sambanova.ai/v1",
    env_keys=("SAMBANOVA_API_KEY",), discover=True, aggregator=True, website="https://cloud.sambanova.ai", models=[],
)
NVIDIA = ProviderSpec(
    id="nvidia", name="NVIDIA NIM", kind="openai_compat", base_url="https://integrate.api.nvidia.com/v1",
    env_keys=("NVIDIA_API_KEY",), discover=True, aggregator=True, website="https://build.nvidia.com", models=[],
)
# A dedicated variable, not HF_TOKEN: a token made for downloading models shouldn't start paying for inference.
HUGGINGFACE = ProviderSpec(
    id="huggingface", name="Hugging Face", kind="openai_compat", base_url="https://router.huggingface.co/v1",
    env_keys=("HUGGINGFACE_API_KEY",), discover=True, aggregator=True,
    website="https://huggingface.co/settings/tokens", models=[],
)
HYPERBOLIC = ProviderSpec(
    id="hyperbolic", name="Hyperbolic", kind="openai_compat", base_url="https://api.hyperbolic.xyz/v1",
    env_keys=("HYPERBOLIC_API_KEY",), discover=True, aggregator=True, website="https://app.hyperbolic.xyz", models=[],
)
MOONSHOT = ProviderSpec(
    id="moonshot", name="Moonshot AI (Kimi)", kind="openai_compat", base_url="https://api.moonshot.ai/v1",
    env_keys=("MOONSHOT_API_KEY",), discover=True, website="https://platform.moonshot.ai", models=[],
)
QWEN = ProviderSpec(
    id="qwen", name="Alibaba Qwen", kind="openai_compat",
    base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    env_keys=("DASHSCOPE_API_KEY",), discover=True, website="https://www.alibabacloud.com/en/product/modelstudio",
    models=[
        M("qwen", "qwen-max", "Qwen Max", q(0.88, code=0.87, translation=0.9), 1.6, 6.4,
          ctx=32_768, out=8_192, tps=40, ttft=1500, tier="premium", desc="Alibaba's flagship model"),
        M("qwen", "qwen-plus", "Qwen Plus", q(0.83, translation=0.88), 0.4, 1.2,
          ctx=131_072, out=16_384, tps=70, ttft=900, desc="Balanced quality and cost"),
        M("qwen", "qwen-turbo", "Qwen Turbo", q(0.72, translation=0.8), 0.05, 0.2, ctx=1_000_000, out=16_384,
          tps=120, ttft=600, caps=("text", "code", "fast", "cheap", "long_context"), desc="Fast and cheap"),
        M("qwen", "qwen3-coder-plus", "Qwen3 Coder Plus", q(0.8, code=0.9, website_build=0.86, debug=0.88), 1.0, 5.0,
          ctx=1_000_000, out=65_536, tps=70, ttft=1000, tier="premium", caps=("text", "code", "long_context"),
          desc="Coding specialist"),
        M("qwen", "qwen-vl-max", "Qwen VL Max", q(0.8), 0.8, 3.2, ctx=131_072, out=8_192, tps=50, ttft=1200,
          caps=("text", "code", "vision"), desc="Reads images and documents"),
    ],
)
# Cohere's OpenAI-compatible endpoint. Its model names carry a date, and it may not take
# stream_options, so the models are listed here instead of discovered.
COHERE = ProviderSpec(
    id="cohere", name="Cohere", kind="openai_compat", base_url="https://api.cohere.ai/compatibility/v1",
    env_keys=("COHERE_API_KEY",), stream_usage=False, website="https://dashboard.cohere.com/api-keys",
    models=[
        M("cohere", "command-a-03-2025", "Command A", q(0.84, research=0.86, document=0.88, translation=0.88), 2.5, 10.0,
          ctx=256_000, out=8_000, tps=75, ttft=900, tier="premium", desc="Grounded answers over documents"),
        M("cohere", "command-r7b-12-2024", "Command R7B", q(0.66), 0.0375, 0.15, ctx=128_000, out=4_000, tps=150,
          ttft=400, caps=("text", "code", "fast", "cheap"), desc="Small and quick"),
    ],
)

# ---- Model makers with their own API (each also lists its models, so new ones show up by themselves)
ZAI = ProviderSpec(
    id="zai", name="Z.ai (GLM)", kind="openai_compat", base_url="https://api.z.ai/api/paas/v4",
    env_keys=("ZAI_API_KEY",), discover=True, website="https://z.ai/manage-apikey/apikey-list",
    models=[
        M("zai", "glm-5.1", "GLM-5.1", q(0.9, code=0.92, website_build=0.9, debug=0.9), 1.0, 3.2,
          ctx=200_000, out=32_000, tps=70, ttft=1500, caps=("text", "code", "reasoning"),
          desc="Z.ai's flagship for long, multi-step work and coding"),
    ],
)
MINIMAX = ProviderSpec(
    id="minimax", name="MiniMax", kind="openai_compat", base_url="https://api.minimax.io/v1",
    env_keys=("MINIMAX_API_KEY",), discover=True, website="https://platform.minimax.io",
    models=[
        M("minimax", "MiniMax-M3", "MiniMax M3", q(0.88, code=0.9, website_build=0.88), 0.4, 1.6,
          ctx=200_000, out=32_000, tps=90, ttft=1800, caps=("text", "code", "reasoning", "vision"),
          desc="Reasoning, coding and long tasks; reads images"),
    ],
)
# ---- Hosts and gateways with many models (one key adds dozens; discovered from your account)
VERCEL = ProviderSpec(
    id="vercel", name="Vercel AI Gateway", kind="openai_compat", base_url="https://ai-gateway.vercel.sh/v1",
    env_keys=("AI_GATEWAY_API_KEY",), discover=True, aggregator=True,
    website="https://vercel.com/docs/ai-gateway", models=[],
)
REQUESTY = ProviderSpec(
    id="requesty", name="Requesty", kind="openai_compat", base_url="https://router.requesty.ai/v1",
    env_keys=("REQUESTY_API_KEY",), discover=True, aggregator=True, website="https://app.requesty.ai", models=[],
)
NOVITA = ProviderSpec(
    id="novita", name="Novita AI", kind="openai_compat", base_url="https://api.novita.ai/v3/openai",
    env_keys=("NOVITA_API_KEY",), discover=True, aggregator=True, website="https://novita.ai/settings/key-management",
    models=[],
)
NEBIUS = ProviderSpec(
    id="nebius", name="Nebius Token Factory", kind="openai_compat", base_url="https://api.tokenfactory.nebius.com/v1",
    env_keys=("NEBIUS_API_KEY",), discover=True, aggregator=True, website="https://tokenfactory.nebius.com", models=[],
)
SILICONFLOW = ProviderSpec(
    id="siliconflow", name="SiliconFlow", kind="openai_compat", base_url="https://api.siliconflow.com/v1",
    env_keys=("SILICONFLOW_API_KEY",), discover=True, aggregator=True, website="https://cloud.siliconflow.com", models=[],
)
BASETEN = ProviderSpec(
    id="baseten", name="Baseten", kind="openai_compat", base_url="https://inference.baseten.co/v1",
    env_keys=("BASETEN_API_KEY",), discover=True, aggregator=True, website="https://app.baseten.co", models=[],
)
CHUTES = ProviderSpec(
    id="chutes", name="Chutes", kind="openai_compat", base_url="https://llm.chutes.ai/v1",
    env_keys=("CHUTES_API_KEY",), discover=True, aggregator=True, website="https://chutes.ai", models=[],
)
# A flat monthly plan with a few requests at a time, rather than pay per token.
FEATHERLESS = ProviderSpec(
    id="featherless", name="Featherless AI", kind="openai_compat", base_url="https://api.featherless.ai/v1",
    env_keys=("FEATHERLESS_API_KEY",), discover=True, aggregator=True, website="https://featherless.ai/account/api-keys",
    models=[],
)

# ---- Free tiers (added 2026-12-14). Free allowances change often and are usually meant for personal use
# or prototyping: check each one's terms before charging users for answers it gives. None of these is
# assumed to report token usage while streaming, so usage is estimated.
CLOUDFLARE = ProviderSpec(  # 10,000 free "neurons" a day; the address carries your account id
    id="cloudflare", name="Cloudflare Workers AI", kind="openai_compat",
    base_url="https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1",
    env_keys=("CLOUDFLARE_API_TOKEN",), stream_usage=False, website="https://dash.cloudflare.com/profile/api-tokens",
    models=[
        M("cloudflare", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "Llama 3.3 70B (Cloudflare)", q(0.74, code=0.66), 0.29, 2.25,
          ctx=24_000, out=4_000, tps=60, ttft=900, desc="Free daily allowance on Cloudflare"),
        M("cloudflare", "@cf/openai/gpt-oss-120b", "gpt-oss-120b (Cloudflare)", q(0.87, code=0.87), 0.35, 0.75,
          ctx=128_000, out=8_000, tps=60, ttft=1200, caps=("text", "code", "reasoning"), desc="OpenAI's open-weight model"),
        M("cloudflare", "@cf/black-forest-labs/flux-1-schnell", "FLUX.1 schnell (Cloudflare)", {"image": 0.8}, 0.0, 0.0,
          caps=("image_gen",), params={"workers_ai": True, "steps": 6}, image_price=0.001,
          desc="Fast pictures from text, from the free daily allowance"),
    ],
)
SCALEWAY = ProviderSpec(  # 1,000,000 free tokens for new accounts
    id="scaleway", name="Scaleway Generative APIs", kind="openai_compat", base_url="https://api.scaleway.ai/v1",
    env_keys=("SCALEWAY_API_KEY",), discover=True, aggregator=True, stream_usage=False,
    website="https://console.scaleway.com/generative-api", models=[],
)
OVHCLOUD = ProviderSpec(  # rate-limited free use; a key from a project with a payment method lifts the limit
    id="ovhcloud", name="OVHcloud AI Endpoints", kind="openai_compat",
    base_url="https://oai.endpoints.kepler.ai.cloud.ovh.net/v1", env_keys=("OVH_AI_ENDPOINTS_ACCESS_TOKEN",),
    discover=True, aggregator=True, stream_usage=False, website="https://endpoints.ai.cloud.ovh.net", models=[],
)
MODELSCOPE = ProviderSpec(  # about 2,000 free calls a day (sign-up needs a verified account)
    id="modelscope", name="ModelScope", kind="openai_compat", base_url="https://api-inference.modelscope.cn/v1",
    env_keys=("MODELSCOPE_API_KEY",), discover=True, aggregator=True, stream_usage=False,
    website="https://modelscope.cn/my/myaccesstoken", models=[],
)
ZHIPU = ProviderSpec(  # Zhipu's mainland platform (separate account from Z.ai); its Flash models are free
    id="zhipu", name="Zhipu BigModel", kind="openai_compat", base_url="https://open.bigmodel.cn/api/paas/v4",
    env_keys=("ZHIPU_API_KEY",), stream_usage=False, website="https://open.bigmodel.cn/usercenter/apikeys",
    models=[
        M("zhipu", "glm-4.7-flash", "GLM-4.7-Flash", q(0.8, code=0.8, translation=0.84), 0.0, 0.0,
          ctx=128_000, out=8_000, tps=70, ttft=1200, caps=("text", "code", "cheap"), desc="Free on BigModel"),
        M("zhipu", "glm-4-flash-250414", "GLM-4-Flash", q(0.7, translation=0.78), 0.0, 0.0,
          ctx=128_000, out=8_000, tps=90, ttft=800, caps=("text", "code", "fast", "cheap"), desc="Free and fast"),
    ],
)
HUNYUAN = ProviderSpec(  # Tencent; hunyuan-lite was made free
    id="hunyuan", name="Tencent Hunyuan", kind="openai_compat", base_url="https://api.hunyuan.cloud.tencent.com/v1",
    env_keys=("HUNYUAN_API_KEY",), stream_usage=False, website="https://console.cloud.tencent.com/hunyuan/api-key",
    models=[
        M("hunyuan", "hunyuan-lite", "Hunyuan Lite", q(0.66, translation=0.75), 0.0, 0.0,
          ctx=250_000, out=6_000, tps=80, ttft=900, caps=("text", "fast", "cheap"), desc="Free, long context"),
    ],
)
SPARK = ProviderSpec(  # iFlytek; the key is the "APIPassword" from the HTTP console
    id="spark", name="iFlytek Spark", kind="openai_compat", base_url="https://spark-api-open.xf-yun.com/v1",
    env_keys=("SPARK_API_KEY",), stream_usage=False, website="https://console.xfyun.cn/services/cbm",
    models=[
        M("spark", "lite", "Spark Lite", q(0.6, translation=0.7), 0.0, 0.0, ctx=8_000, out=4_000, tps=60, ttft=900,
          caps=("text", "fast", "cheap"), desc="Free; short context"),
    ],
)
QIANFAN = ProviderSpec(  # Baidu; models come from your account's list
    id="qianfan", name="Baidu Qianfan", kind="openai_compat", base_url="https://qianfan.baidubce.com/v2",
    env_keys=("QIANFAN_API_KEY",), discover=True, aggregator=True, stream_usage=False,
    website="https://console.bce.baidu.com/iam/#/iam/apikey/list", models=[],
)
LLM7 = ProviderSpec(  # free; a free email token raises the rate limit
    id="llm7", name="LLM7.io", kind="openai_compat", base_url="https://api.llm7.io/v1",
    env_keys=("LLM7_API_KEY",), discover=True, aggregator=True, stream_usage=False, website="https://token.llm7.io",
    models=[],
)
POLLINATIONS = ProviderSpec(  # free; a free key from the dashboard raises the rate limit
    id="pollinations", name="Pollinations", kind="openai_compat", base_url="https://gen.pollinations.ai/v1",
    env_keys=("POLLINATIONS_API_KEY",), discover=True, aggregator=True, stream_usage=False,
    website="https://enter.pollinations.ai", models=[],
)

FREE_TIER_PROVIDERS = (CLOUDFLARE, SCALEWAY, OVHCLOUD, MODELSCOPE, ZHIPU, HUNYUAN, SPARK, QIANFAN, LLM7, POLLINATIONS)

CLOUD_PROVIDERS: list[ProviderSpec] = [
    OPENAI, ANTHROPIC, GOOGLE, GROQ, DEEPSEEK, MISTRAL, XAI, PERPLEXITY, QWEN, MOONSHOT, COHERE, ZAI, MINIMAX,
    OPENROUTER, TOGETHER, FIREWORKS, CEREBRAS, DEEPINFRA, SAMBANOVA, NVIDIA, HUGGINGFACE, HYPERBOLIC,
    VERCEL, REQUESTY, NOVITA, NEBIUS, SILICONFLOW, BASETEN, CHUTES, FEATHERLESS, *FREE_TIER_PROVIDERS,
]
CLOUD_BY_ID: dict[str, ProviderSpec] = {p.id: p for p in CLOUD_PROVIDERS}

# --------------------------------------------------------------------------------
# Simulated providers: let you click through the whole product with zero keys.
# Three of them, so routing, team mode and cross-provider failover are all visible.
# --------------------------------------------------------------------------------
SIM_A = ProviderSpec(
    id="sim-a", name="Simulator A", kind="mock", requires_key=False, is_mock=True,
    models=[
        M("sim-a", "atlas", "Atlas (sim)", q(0.86, code=0.84, research=0.85, document=0.87), 1.0, 8.0,
          ctx=200_000, out=32_000, tps=95, ttft=650, caps=("text", "code", "reasoning", "vision"), mock=True,
          desc="Simulated generalist that can read images"),
        M("sim-a", "forge", "Forge (sim)", q(0.8, code=0.93, website_build=0.92, debug=0.92), 1.2, 10.0,
          ctx=200_000, out=32_000, tps=110, ttft=700, mock=True, desc="Simulated code specialist"),
    ],
)
SIM_B = ProviderSpec(
    id="sim-b", name="Simulator B", kind="mock", requires_key=False, is_mock=True,
    models=[
        M("sim-b", "swift", "Swift (sim)", q(0.7, translation=0.78), 0.05, 0.30, out=16_000, tps=240, ttft=250,
          caps=("text", "code", "fast", "cheap"), mock=True, desc="Simulated fast and cheap model"),
        M("sim-b", "muse", "Muse (sim)", q(0.82, document=0.92, website_build=0.86, translation=0.88, code=0.7),
          0.6, 4.0, out=16_000, tps=120, ttft=500, mock=True, desc="Simulated writer and designer"),
    ],
)
SIM_C = ProviderSpec(
    id="sim-c", name="Simulator C", kind="mock", requires_key=False, is_mock=True,
    models=[
        M("sim-c", "sage", "Sage (sim)", q(0.95, code=0.94, website_build=0.93, research=0.95, data_analysis=0.95),
          4.0, 20.0, ctx=500_000, out=64_000, tps=60, ttft=1600, tier="premium",
          caps=("text", "code", "reasoning", "long_context", "vision"), mock=True,
          desc="Simulated frontier reasoner that can read images"),
        M("sim-c", "pixel", "Pixel (sim)", {"image": 0.85}, 0.0, 0.0, caps=("image_gen",), image_price=0.02,
          mock=True, desc="Simulated image model"),
    ],
)
MOCK_PROVIDERS: list[ProviderSpec] = [SIM_A, SIM_B, SIM_C]
# Relative flakiness of each simulator (x MOCK_FAILURE_RATE) so failover happens naturally.
MOCK_FLAKINESS: dict[str, float] = {"sim-a": 0.5, "sim-b": 2.0, "sim-c": 0.5}
