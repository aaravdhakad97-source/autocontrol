"""Live Provider Registry.

Builds the set of usable providers/models from:
  * the catalog + keys found in .env (re-read every 10 s - paste a key, it goes live)
  * keys added from the admin dashboard (encrypted in the database)
  * OpenAI-compatible servers added from the admin dashboard (custom.py)
  * a local Ollama server, if one is running
  * the simulators (MOCK_PROVIDERS=auto turns them on only while no cloud key exists)
Also runs the background health loop: health checks, circuit-breaker recovery,
re-probing of bad keys and model discovery.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import time
from dataclasses import replace
from typing import Any

import httpx
from dotenv import dotenv_values
from sqlalchemy import select

from .. import alerts, settings_store
from ..config import ENV_FILE, settings
from ..db import SessionLocal
from ..models import HealthEvent, ProviderKey
from ..security import decrypt_secret, short_hash
from . import custom, profiles
from .anthropic_adapter import AnthropicAdapter
from .base import GenerateRequest, ModelSpec, ProviderAdapter, ProviderError, ProviderSpec
from .catalog import CLOUD_BY_ID, CLOUD_PROVIDERS, MOCK_PROVIDERS, q
from .health import health
from .keys import KeyPool, KeyState
from .mock import MockAdapter, MockRuntime
from .ollama import OllamaAdapter
from .ollama import busy as ollama_busy
from .openai_compat import OpenAICompatAdapter

log = logging.getLogger("engine.registry")

_DATED = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8}|\d{4})$")
_PLACEHOLDER = re.compile(r"^(your[-_]|sk-\.\.\.|xxx|changeme|<)", re.I)
_URL_PART = re.compile(r"[A-Za-z0-9_-]{1,64}")
SHORT_REST_S = 300.0  # a model that is back within this long is worth keeping at the end of the list
QUICK_PLACES = 4  # small quick models a provider keeps next to its 12 best
# How many discovered models one aggregator key adds, best first: the strongest, strong and cheap, and free ones.
AGGREGATOR_PAID, AGGREGATOR_VALUE, AGGREGATOR_FREE = 20, 20, 20
VALUE_PRICE_OUT = 4.0  # USD per million output tokens
BALANCE_TTL_S = 3900  # a balance learned from a refusal is trusted this long (the owner may top up)
RETIRED_KEY = "retired_models"
RETIRE_DAYS = 7
STRIKE_MEMORY_S = 2 * 86_400  # how long an empty account's refusals count toward a longer pause
STATS_KEY = "model_stats"  # measured speed and reliability per model, so a restart doesn't start from guesses
QUOTA_KEY = "key_quota"  # keys out of credit: key id -> {"scope", "until"}, so a restart doesn't try them all again


def _pretty_local(name: str) -> str:
    base, _, tag = name.partition(":")
    base = base.split("/")[-1]
    pretty = base[:1].upper() + base[1:]
    return f"{pretty} {tag.upper()}".strip() if tag and tag != "latest" else pretty


class Registry:
    def __init__(self) -> None:
        self.providers: dict[str, ProviderSpec] = {}
        self.models: dict[str, ModelSpec] = {}
        self.adapters: dict[str, ProviderAdapter] = {}
        self.keys = KeyPool()
        self.mock_runtime = MockRuntime()
        self.disabled_models: set[str] = set()
        self.unavailable: set[str] = set()
        # Models that answered "not found" (retired, or not on this account): model id -> when. They stay
        # hidden for RETIRE_DAYS even if the provider still lists them, and the list survives restarts.
        self.retired: dict[str, float] = {}
        self.discovered: dict[str, list[ModelSpec]] = {}
        self.discovery_info: dict[str, dict[str, Any]] = {}
        self.custom: dict[str, ProviderSpec] = {}  # added from the dashboard
        self._custom_records: dict[str, dict[str, Any]] = {}
        self.mock_mode = False
        self.http: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._env_mtime = 0.0
        self._file_values: dict[str, str] = {}
        self._filled_specs: dict[str, ProviderSpec] = {}
        self._ollama_cache: dict[str, dict[str, Any]] = {}
        self._key_probe_at: dict[str, float] = {}
        self._account_probe_at: dict[str, float] = {}
        self._balance: dict[str, tuple[float, float]] = {}  # provider -> (USD left, when we learned it)
        self._saved_stats: dict[str, dict[str, float]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()

    # ------------------------------------------------------------------ setup
    async def start(self) -> None:
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=40,
                                keepalive_expiry=90.0),
            headers={"User-Agent": "master-engine/0.1"},
        )
        CLOUD_BY_ID["openrouter"].headers.update({"HTTP-Referer": settings.public_url, "X-Title": settings.brand_name})
        health.killed = set(settings_store.get("killed_providers") or [])
        self.disabled_models = set(settings_store.get("disabled_models") or [])
        cutoff = time.time() - RETIRE_DAYS * 86_400
        self.retired = {m: float(at) for m, at in (settings_store.get(RETIRED_KEY) or {}).items() if float(at) > cutoff}
        self.unavailable |= set(self.retired)
        sim = settings_store.get("simulator") or {}
        self.mock_runtime.outage = {k: bool(v) for k, v in (sim.get("outage") or {}).items()}
        self.mock_runtime.failure_rate = {k: float(v) for k, v in (sim.get("failure_rate") or {}).items()}
        self.mock_runtime.rejected_key = {k: bool(v) for k, v in (sim.get("rejected_key") or {}).items()}
        self._file_values = {k: v for k, v in dotenv_values(ENV_FILE).items() if v is not None}
        self._env_mtime = self._mtime()
        self.load_custom()
        await self.rebuild()
        self._restore_quota()
        health.restore(settings_store.get(STATS_KEY))
        self.spawn_discovery()

    def load_custom(self) -> None:
        """Specs for the providers added in the dashboard. Unchanged ones keep their spec, so their
        adapter and discovered models stay; removed ones are forgotten."""
        specs: dict[str, ProviderSpec] = {}
        records: dict[str, dict[str, Any]] = {}
        for record in custom.records():
            pid = record["id"]
            old = self.custom.get(pid)
            specs[pid] = old if old is not None and self._custom_records.get(pid) == record else custom.build_spec(record)
            records[pid] = record
        for pid in set(self.custom) - set(specs):
            self.forget(pid)
        self.custom, self._custom_records = specs, records

    def forget(self, provider_id: str) -> None:
        """Drop what the engine learned about a provider that was removed."""
        self.keys.drop(provider_id)
        self.adapters.pop(provider_id, None)
        self.discovered.pop(provider_id, None)
        self.discovery_info.pop(provider_id, None)
        prefix = f"{provider_id}/"
        self.unavailable = {m for m in self.unavailable if not m.startswith(prefix)}
        self.retired = {m: at for m, at in self.retired.items() if not m.startswith(prefix)}
        health.providers.pop(provider_id, None)
        for model_id in [m for m in health.models if m.startswith(prefix)]:
            health.models.pop(model_id, None)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        with contextlib.suppress(Exception):
            await self.save_stats()
        if self.http is not None:
            await self.http.aclose()

    async def save_stats(self) -> None:
        stats = {m: s for m, s in health.export().items() if m in self.models}
        if stats and stats != self._saved_stats:
            self._saved_stats = stats
            await settings_store.set_value(STATS_KEY, stats)

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    def _mtime() -> float:
        try:
            return ENV_FILE.stat().st_mtime
        except OSError:
            return 0.0

    def _make_adapter(self, spec: ProviderSpec) -> ProviderAdapter:
        assert self.http is not None
        if spec.kind == "anthropic":
            return AnthropicAdapter(spec)
        if spec.kind == "ollama":
            return OllamaAdapter(spec, self.http)
        if spec.kind == "mock":
            return MockAdapter(spec, self.mock_runtime)
        return OpenAICompatAdapter(spec, self.http)

    # ------------------------------------------------------------------- keys
    @staticmethod
    def _env_entries(spec: ProviderSpec) -> list[tuple[str, str, str, str]]:
        seen: set[str] = set()
        entries: list[tuple[str, str, str, str]] = []
        for name in spec.env_keys:
            for raw in os.environ.get(name, "").split(","):
                key = raw.strip().strip('"').strip("'")
                if not key or key in seen or _PLACEHOLDER.search(key):
                    continue
                seen.add(key)
                entries.append((f"env-{short_hash(key)}", name, key, "env"))
        return entries

    @staticmethod
    async def _db_entries() -> dict[str, list[tuple[str, str, str, str]]]:
        out: dict[str, list[tuple[str, str, str, str]]] = {}
        try:
            async with SessionLocal() as session:
                rows = (await session.execute(select(ProviderKey).where(ProviderKey.status != "disabled"))).scalars().all()
        except Exception as exc:  # table may not exist during first boot
            log.debug("No dashboard keys loaded: %s", exc)
            return out
        for row in rows:
            secret = decrypt_secret(row.key_encrypted)
            if secret:
                out.setdefault(row.provider_id, []).append((row.id, row.label or "dashboard", secret, "db"))
        return out

    def _filled(self, spec: ProviderSpec) -> ProviderSpec | None:
        """Put settings such as an account id into the provider's address ({NAME} parts).

        Only plain ids (letters, digits, - and _) are accepted, so a setting can't change the host or path.
        The filled copy is reused while the address stays the same, so its adapter isn't rebuilt every reload.
        """
        def value(match: re.Match[str]) -> str:
            raw = os.environ.get(match.group(1), "").strip().strip('"').strip("'")
            if not _URL_PART.fullmatch(raw) or _PLACEHOLDER.search(raw):
                raise LookupError(match.group(1))
            return raw

        try:
            url = re.sub(r"\{([A-Z0-9_]+)\}", value, spec.base_url)
        except LookupError:
            return None
        cached = self._filled_specs.get(spec.id)
        if cached is None or cached.base_url != url:
            cached = replace(spec, base_url=url)
            self._filled_specs[spec.id] = cached
        return cached

    # ---------------------------------------------------------------- rebuild
    async def rebuild(self) -> None:
        async with self._lock:
            db_keys = await self._db_entries()
            providers: dict[str, ProviderSpec] = {}
            for spec in CLOUD_PROVIDERS:
                entries = self._env_entries(spec) + db_keys.get(spec.id, [])
                if entries and "{" in spec.base_url:
                    spec = self._filled(spec)
                    if spec is None:  # e.g. Cloudflare without its account id: can't be reached yet
                        entries = []
                if not entries or spec is None:
                    self.keys.drop(spec.id)
                    continue
                self.keys.set_keys(spec.id, entries)
                providers[spec.id] = spec
            for spec in self.custom.values():
                entries = db_keys.get(spec.id, [])
                spec.requires_key = bool(entries)  # a server without auth (LM Studio, vLLM...) needs none
                if entries:
                    self.keys.set_keys(spec.id, entries)
                else:
                    self.keys.drop(spec.id)
                if not spec.is_local:
                    providers[spec.id] = spec
            has_cloud = bool(providers)
            for spec in self.custom.values():  # on this machine: counts like Ollama, not as a cloud provider
                if spec.is_local:
                    providers[spec.id] = spec

            if settings.ollama_mode != "off":
                local = await self._detect_ollama()
                if local is not None:
                    providers[local.id] = local

            use_mocks = settings.mock_providers == "on" or (settings.mock_providers == "auto" and not has_cloud)
            if use_mocks:
                for spec in MOCK_PROVIDERS:
                    providers[spec.id] = spec

            for pid, spec in providers.items():
                current = self.adapters.get(pid)
                if current is None or getattr(current, "spec", None) is not spec:
                    self.adapters[pid] = self._make_adapter(spec)
            self.providers = providers
            self.models = {
                m.id: m for spec in providers.values() for m in [*spec.models, *self.discovered.get(spec.id, [])]
            }
            self.mock_mode = use_mocks and not has_cloud
            log.info(
                "Registry: %d providers, %d models (%s)",
                len(self.providers), len(self.models), ", ".join(sorted(self.providers)) or "none",
            )

    async def _detect_ollama(self) -> ProviderSpec | None:
        assert self.http is not None
        base = settings.ollama_url
        previous = self.providers.get("ollama")
        if previous is not None and ollama_busy():
            return previous  # a local model is generating right now, so Ollama is clearly there
        try:
            resp = await self.http.get(f"{base}/api/tags", timeout=1.5 if previous is None else 6.0)
            if resp.status_code != 200:
                return None
            tags = resp.json().get("models", [])
        except httpx.TimeoutException:
            return previous  # slow (another app may be using it), not gone: keep what we had
        except (httpx.HTTPError, ValueError):
            return None
        spec = ProviderSpec(
            id="ollama", name="Ollama (local)", kind="ollama", base_url=base, requires_key=False,
            is_local=True, website="https://ollama.com",
        )
        prober = OllamaAdapter(spec, self.http)
        models: list[ModelSpec] = []
        for tag in tags:
            name = tag.get("name") or tag.get("model")
            if not name or "embed" in name.lower():
                continue
            cache_key = f"{name}@{tag.get('modified_at')}"
            info = self._ollama_cache.get(cache_key)
            if info is None:
                info = await prober.show(name)
                self._ollama_cache[cache_key] = info
            caps = set(info.get("capabilities") or ["completion"])
            if "completion" not in caps:
                continue
            details = tag.get("details") or {}
            size = str(details.get("parameter_size") or "")
            ctx = 32_768
            for key, value in (info.get("model_info") or {}).items():
                if key.endswith(".context_length") and isinstance(value, int):
                    ctx = value
            base_q = profiles.local_quality(size)
            models.append(ModelSpec(
                id=f"ollama/{name}", provider_id="ollama", api_name=name,
                display_name=f"{_pretty_local(name)} (local)",
                quality=q(base_q, code=base_q - 0.02, website_build=base_q - 0.08),
                context_window=min(ctx, 131_072), max_output=8_192, speed_tps=8.0, ttft_ms=4_000,
                capabilities=frozenset({"text", "code", "local"} | ({"vision"} if "vision" in caps else set())),
                params={"thinking": "thinking" in caps, "size_bytes": int(tag.get("size") or 0)},
                description=f"Runs privately on this computer{f' · {size}' if size else ''}",
                is_local=True,
            ))
        if not models:
            return None
        if previous is not None and [m.id for m in previous.models] == [m.id for m in models]:
            return previous  # unchanged: keep the adapter and its measured speed
        spec.models = models
        return spec

    # ------------------------------------------------------------- discovery
    def spawn_discovery(self, provider_ids: list[str] | None = None) -> None:
        for pid in provider_ids or list(self.providers):
            spec = self.providers.get(pid)
            if spec is not None and spec.discover and not spec.is_mock:
                self._spawn(self.discover(pid))

    async def discover(self, provider_id: str) -> None:
        spec = self.providers.get(provider_id)
        adapter = self.adapters.get(provider_id)
        if spec is None or adapter is None:
            return
        # An account without credit still lists its models, and its free ones still answer.
        key = (self.keys.acquire(provider_id) or self.keys.acquire(provider_id, free=True)) if spec.requires_key else None
        if spec.requires_key and key is None:
            return
        try:
            listed = await adapter.list_models(key.secret if key else None)
        except ProviderError as exc:
            self.discovery_info[provider_id] = {"ok": False, "error": exc.message, "at": time.time()}
            if exc.key_scoped and key is not None:
                if self.keys.report_failure(key, exc) == "quota":
                    self.remember_quota(key, None)
            return
        except Exception as exc:  # never let discovery crash the engine
            self.discovery_info[provider_id] = {"ok": False, "error": type(exc).__name__, "at": time.time()}
            return
        await self.apply_listing(provider_id, listed)

    async def apply_listing(self, provider_id: str, listed: list[dict[str, Any]]) -> None:
        """Use what a provider's /models answered: hide catalog models this account can't use and add
        the known families it offers (for a custom server: every chat model it lists)."""
        spec = self.providers.get(provider_id)
        if spec is None:
            return
        is_custom = provider_id in self.custom
        ids = {str(item.get("id")) for item in listed}
        retired = self.retired_ids()
        if ids and not is_custom:  # names an admin typed for a custom server are trusted as they are
            for model in spec.models:
                if model.api_name in ids and model.id not in retired:
                    self.unavailable.discard(model.id)
                else:
                    self.unavailable.add(model.id)
        static = {m.api_name for m in spec.models}
        extras: list[ModelSpec] = []
        for item in listed:
            name = str(item.get("id"))
            if name in static or (_DATED.search(name) and not spec.aggregator) or f"{provider_id}/{name}" in retired:
                continue
            profile = profiles.for_server(name, item, spec.is_local) if is_custom else profiles.match(name)
            if profile is not None:
                extras.append(profiles.build_discovered(spec, item, profile))
        extras.sort(key=lambda m: m.q("chat"), reverse=True)
        if spec.aggregator:
            # Free models keep their own places: sorted by quality alone, the paid ones took every slot, and an
            # account without credit was left with nothing it could use.
            free = [m for m in extras if m.is_free]
            paid = [m for m in extras if not m.is_free]
            # The same goes for strong models that cost little: a small balance builds dozens of sites with them.
            value = [m for m in paid if m.q("chat") >= 0.82 and m.price_out <= VALUE_PRICE_OUT][:AGGREGATOR_VALUE]
            picked = {m.id for m in value}
            extras = [m for m in paid if m.id not in picked][:AGGREGATOR_PAID] + value + free[:AGGREGATOR_FREE]
        else:
            # Small quick models keep places too: they have limits of their own, and sorted by quality alone they
            # were all cut off, so nobody was left once the big ones' free limits were used up.
            quick = [m for m in extras[12:] if {"fast", "cheap"} <= m.capabilities]
            extras = extras[:12] + sorted(quick, key=lambda m: not m.api_name.endswith("-latest"))[:QUICK_PLACES]
        self.discovered[provider_id] = extras
        self.discovery_info[provider_id] = {
            "ok": True, "listed": len(listed), "added": len(self.discovered[provider_id]),
            "hidden": sorted(m.display_name for m in spec.models if m.id in self.unavailable), "at": time.time(),
        }
        await self.rebuild()

    # ------------------------------------------------------------- env reload
    def _reload_env_file(self) -> None:
        values = {k: v for k, v in dotenv_values(ENV_FILE).items() if v is not None}
        for name in self._file_values:
            if not values.get(name):
                os.environ.pop(name, None)
        for name, value in values.items():
            os.environ[name] = value
        self._file_values = values

    async def maybe_reload_env(self) -> bool:
        mtime = self._mtime()
        if mtime == self._env_mtime:
            return False
        self._env_mtime = mtime
        self._reload_env_file()
        before = set(self.providers)
        await self.rebuild()
        added = sorted(set(self.providers) - before)
        if added:
            log.info("New providers from .env: %s", ", ".join(added))
            self.spawn_discovery(added)
        return True

    # ---------------------------------------------------------- out of credit
    def _restore_quota(self) -> None:
        """After a restart, keys that ran out of credit stay parked for the rest of their hour. Otherwise the
        first question after every start would wait for each empty account to refuse it again."""
        now = time.time()
        saved = {k: v for k, v in (settings_store.get(QUOTA_KEY) or {}).items() if float(v.get("until") or 0) > now}
        for spec in self.providers.values():
            for key in self.keys.keys(spec.id):
                entry = saved.get(key.id)
                if entry is None:
                    continue
                until = time.monotonic() + float(entry["until"]) - now
                if entry.get("kind") == "invalid":
                    key.status, key.last_error = "invalid", "rejected before the last restart"
                elif entry.get("scope"):
                    key.blocked_until[str(entry["scope"])] = until
                else:
                    key.status, key.cooldown_until = "quota", until

    def remember_quota(self, key: KeyState, scope: str | None, kind: str = "quota") -> None:
        """Keep a key's problem across restarts. An account that is still empty each time it's tried is
        skipped for longer every time (1, 2, 4… hours, at most a day), so the first question after a break
        doesn't wait for every empty account to refuse it again. A rejected key stays parked for a day,
        or until the health loop sees it work."""
        now = time.time()
        mono = time.monotonic()
        stored = dict(settings_store.get(QUOTA_KEY) or {})
        previous = stored.get(key.id) or {}
        # Strikes are remembered for two days after the last one ran out, so a refill resets them.
        saved = {k: v for k, v in stored.items()
                 if float(v.get("until") or 0) > now - (STRIKE_MEMORY_S if v.get("strikes") else 0)}
        if kind == "invalid":
            saved[key.id] = {"scope": None, "kind": "invalid", "until": now + 86_400}
        else:
            until = key.blocked_until.get(scope, 0.0) if scope else key.cooldown_until
            entry: dict[str, Any] = {"scope": scope, "until": now + max(0.0, until - mono)}
            if kind == "payment":
                strikes = int(previous.get("strikes") or 0) + 1 if previous.get("kind") == "payment" else 1
                park = min(86_400.0, 3_600.0 * 2 ** (strikes - 1))
                entry.update(kind="payment", strikes=strikes, until=now + park)
                if scope:
                    key.blocked_until[scope] = mono + park
                else:
                    key.cooldown_until = mono + park
            saved[key.id] = entry
        self._spawn(settings_store.set_value(QUOTA_KEY, saved))

    def forget_quota(self, key: KeyState) -> None:
        """The key answered again (the account was topped up, or the key works after all)."""
        saved = dict(settings_store.get(QUOTA_KEY) or {})
        if saved.pop(key.id, None) is not None:
            self._spawn(settings_store.set_value(QUOTA_KEY, saved))

    # --------------------------------------------------------- retired models
    def retired_ids(self) -> set[str]:
        cutoff = time.time() - RETIRE_DAYS * 86_400
        return {m for m, at in self.retired.items() if at > cutoff}

    def retire(self, model_id: str) -> None:
        """A model answered "not found": hide it (and keep it hidden across restarts) for a few days."""
        self.unavailable.add(model_id)
        if model_id in self.retired_ids():
            return
        self.retired[model_id] = time.time()
        log.info("Hiding %s for %d days: the provider says it isn't available", model_id, RETIRE_DAYS)
        self._spawn(settings_store.set_value(RETIRED_KEY, dict(self.retired)))

    async def unretire(self, model_id: str) -> None:
        """An admin switched the model back on: try it again right away."""
        self.unavailable.discard(model_id)
        if self.retired.pop(model_id, None) is not None:
            await settings_store.set_value(RETIRED_KEY, dict(self.retired))

    # ----------------------------------------------------------------- lookups
    def provider_problem(self, provider_id: str, *, free: bool = False) -> str | None:
        """Why a provider can't answer right now, as the end of a sentence ("Anthropic is out of credit"),
        or None when it has a usable key (or needs none). `free`: asking about one of its free models."""
        spec = self.providers.get(provider_id) or CLOUD_BY_ID.get(provider_id) or self.custom.get(provider_id)
        if spec is None:
            return "isn't connected"
        if provider_id not in self.providers:
            return "isn't connected (no API key in .env or Admin → Providers)"
        if not spec.requires_key or self.keys.has_usable(provider_id, free=free):
            return None
        keys = self.keys.keys(provider_id)
        statuses = {k.status for k in keys}
        if "quota" in statuses or (not free and any(k.blocked("paid") for k in keys)):
            return "is out of credit on its account"
        if "invalid" in statuses:
            return "had its API key rejected"
        if "cooling" in statuses or (free and any(k.blocked("free") for k in keys)):
            return "is rate-limited for a few minutes"
        return "has no usable API key"

    def key_scope(self, model: ModelSpec, error: ProviderError) -> str | None:
        """"paid" or "free" when a key problem only concerns that kind of model, because the provider also
        has models of the other kind: out of credit still runs OpenRouter's free models, and a free model's
        rate limit doesn't stop the paid ones. None: the whole key is affected."""
        if error.kind == "payment" and not model.is_free:
            other_free = True
        elif error.kind == "rate_limit" and model.is_free:
            other_free = False
        else:
            return None
        if any(m.provider_id == model.provider_id and m.is_free is other_free and m.id not in self.disabled_models
               and m.id not in self.unavailable for m in self.models.values()):
            return "free" if model.is_free else "paid"
        return None

    def learn_balance(self, model: ModelSpec, tokens: int) -> None:
        """The provider said how many output tokens of this model the account can still pay for."""
        if model.price_out > 0:
            self._balance[model.provider_id] = (tokens * model.price_out / 1_000_000, time.monotonic())

    def affordable(self, model: ModelSpec, output_tokens: int) -> bool:
        """False when the account is known not to have enough left for an answer of this length."""
        usd, at = self._balance.get(model.provider_id, (0.0, 0.0))
        if not at or model.is_free or time.monotonic() - at > BALANCE_TTL_S:
            return True
        return model.cost(0, min(output_tokens, model.max_output)) <= usd

    def wait_left(self, model: ModelSpec) -> float:
        """Seconds until this model can be asked again: its own pause, its provider's, and its key's."""
        spec = self.providers.get(model.provider_id)
        key = self.keys.wait_left(spec.id, free=model.is_free) if spec is not None and spec.requires_key else 0.0
        return max(key, health.wait_left(model))

    def available_models(self, resting: bool = False) -> list[ModelSpec]:
        """The models that can be asked now. `resting`: also those whose key is back within minutes."""
        out: list[ModelSpec] = []
        for model in self.models.values():
            spec = self.providers.get(model.provider_id)
            if spec is None or model.id in self.disabled_models or model.id in self.unavailable:
                continue
            if spec.requires_key and not self.keys.has_usable(spec.id, free=model.is_free) and not (
                    resting and self.keys.wait_left(spec.id, free=model.is_free) <= SHORT_REST_S):
                continue
            out.append(model)
        return out

    def key_problems(self) -> list[str]:
        """Plain-language reasons connected cloud providers can't be used right now (shown to admins)."""
        out: list[str] = []
        for pid, spec in sorted(self.providers.items(), key=lambda item: item[1].name):
            if not spec.requires_key or self.keys.has_usable(pid):
                continue
            keys = self.keys.keys(pid)
            statuses = {k.status for k in keys}
            if "quota" in statuses:
                out.append(f"{spec.name} is out of credit (add credit in its billing page)")
            elif any(k.blocked("paid") for k in keys):
                out.append(f"{spec.name} is out of credit for paid models; its free models still work")
            elif "invalid" in statuses:
                out.append(f"{spec.name} rejected its API key")
            elif "cooling" in statuses:
                out.append(f"{spec.name} is rate-limited for a few minutes")
        return out

    def provider_name(self, provider_id: str) -> str:
        spec = self.providers.get(provider_id)
        return spec.name if spec else provider_id

    def model_public(self, model: ModelSpec) -> dict[str, Any]:
        return model.public(self.provider_name(model.provider_id))

    # ------------------------------------------------------------ health loop
    async def record_event(self, provider_id: str, kind: str, message: str = "", key_id: str | None = None) -> None:
        try:
            async with SessionLocal() as session:
                session.add(HealthEvent(provider_id=provider_id, key_id=key_id, kind=kind, message=message[:300]))
                await session.commit()
        except Exception as exc:
            log.warning("Could not store health event: %s", exc)
        titles = {
            "down": "Provider down", "recovered": "Provider recovered",
            "key_invalid": "API key rejected", "key_quota": "API key out of quota",
        }
        if kind in titles:
            await alerts.send_alert(f"{titles[kind]}: {self.provider_name(provider_id)}", message or kind, self.http)

    async def run_checks(self) -> None:
        for pid, spec in list(self.providers.items()):
            adapter = self.adapters.get(pid)
            if adapter is None or pid in health.killed:
                continue
            if spec.requires_key:
                await self._probe_bad_keys(pid, adapter)
                key = self.keys.acquire(pid)
                if key is None:
                    continue
                secret: str | None = key.secret
            else:
                secret = None
            try:
                ok, message = await asyncio.wait_for(adapter.health_check(secret), timeout=15)
            except Exception as exc:
                ok, message = False, type(exc).__name__
            change = health.record_check(pid, ok, message)
            if change:
                await self.record_event(pid, change, message)

    async def _probe_bad_keys(self, provider_id: str, adapter: ProviderAdapter) -> None:
        """Every 10 minutes, retry keys marked invalid so a fixed key comes back on its own."""
        now = time.monotonic()
        for key in self.keys.keys(provider_id):
            if key.status != "invalid" or now - self._key_probe_at.get(key.id, 0) < 600:
                continue
            self._key_probe_at[key.id] = now
            try:
                ok, _ = await asyncio.wait_for(adapter.health_check(key.secret), timeout=15)
            except Exception:
                ok = False
            if ok:
                self.keys.restore(key)
                self.forget_quota(key)
                await self.record_event(provider_id, "key_restored", f"Key {key.label} works again", key.id)

    async def probe_accounts(self) -> None:
        """Ask one tiny question per cloud account that hasn't answered lately, so an empty account is found out
        here and not by someone waiting for an answer. Runs at start and whenever an account's hour is over."""
        async def one(spec: ProviderSpec, adapter: ProviderAdapter, key: KeyState) -> None:
            models = [m for m in self.models.values() if m.provider_id == spec.id and "text" in m.capabilities and not m.is_mock
                      and not m.is_free and m.id not in self.unavailable and m.id not in self.disabled_models]
            if not models:
                return
            model = min(models, key=lambda m: ("reasoning" in m.capabilities, m.price_out))
            # The long limit makes a prepaid account say how much it can still pay for; the answer is one word.
            req = GenerateRequest(messages=[{"role": "user", "content": "Reply with the single word ok."}], max_tokens=16_000,
                                  difficulty="easy", role="probe")
            self._account_probe_at[key.id] = time.monotonic()
            stream = adapter.generate(model, req, key.secret)
            try:
                async with asyncio.timeout(25):
                    async for _ in stream:
                        pass
            except ProviderError as exc:
                log.info("Account check: %s can't use %s (%s)", spec.name, model.id, exc.kind)
                if exc.affordable_tokens is not None:
                    self.learn_balance(model, exc.affordable_tokens)
                elif exc.kind == "not_found":
                    self.retire(model.id)
                elif exc.kind == "payment":
                    scope = self.key_scope(model, exc)
                    if self.keys.report_failure(key, exc, scope=scope) == "quota":
                        self.remember_quota(key, scope, "payment")
            except TimeoutError:
                pass
            finally:
                await stream.aclose()

        jobs = []
        now = time.monotonic()
        for pid, spec in self.providers.items():
            adapter = self.adapters.get(pid)
            if adapter is None or not spec.requires_key or pid in self.custom or pid in health.killed or self.mock_mode:
                continue
            if time.time() - health.breaker(pid).last_ok_at < 3600:
                continue  # it answered someone within the hour
            for key in self.keys.keys(pid):
                if key.usable(now) and now - self._account_probe_at.get(key.id, -3600.0) >= 3600:
                    jobs.append(one(spec, adapter, key))
        await asyncio.gather(*jobs, return_exceptions=True)

    async def check_credit(self) -> None:
        """OpenRouter says how much is left on the account. Knowing it, nobody waits for a paid model that will refuse, and
        after a top-up the best models are back within minutes (a refusal alone parks them for up to a day)."""
        spec, keys = self.providers.get("openrouter"), self.keys.keys("openrouter")
        if spec is None or len(keys) != 1 or self.http is None:
            return
        try:
            res = await self.http.get(f"{spec.base_url}/credits", headers={"Authorization": f"Bearer {keys[0].secret}"}, timeout=15)
            data = res.json()["data"]
            left = float(data["total_credits"]) - float(data["total_usage"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return  # some keys may not look: then it is found out by asking a model, as before
        self._balance["openrouter"] = (max(0.0, left), time.monotonic())
        if left > 0 and keys[0].blocked("paid"):
            keys[0].blocked_until.pop("paid", None)
            self.forget_quota(keys[0])
            log.info("OpenRouter has credit again: its paid models are back")

    async def health_loop(self) -> None:
        from ..ratelimit import limiter

        tick = 0
        check_every = max(1, settings.health_interval_s // 10)
        while True:
            await asyncio.sleep(10)
            tick += 1
            try:
                await self.maybe_reload_env()
                if tick == 1 or tick % 30 == 0:
                    self._spawn(self.probe_accounts())
                    self._spawn(self.check_credit())
                if tick % 30 == 15:
                    await self.save_stats()
                if tick % check_every == 0:
                    await self.run_checks()
                if tick % 6 == 0 and settings.ollama_mode != "off":
                    local = await self._detect_ollama()
                    if (local is None) != ("ollama" not in self.providers) or (
                        local is not None and local is not self.providers.get("ollama")
                    ):
                        await self.rebuild()
                if tick % 2160 == 0:  # every 6 hours
                    self.spawn_discovery()
                elif tick % 30 == 0:  # every 5 minutes: custom servers that were off at their last look (LM Studio...)
                    retry = [pid for pid in self.custom
                             if pid in self.providers and not (self.discovery_info.get(pid) or {}).get("ok")]
                    if retry:
                        self.spawn_discovery(retry)
                if tick % 60 == 0:
                    limiter.sweep()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Health loop error")

    # ------------------------------------------------------------ admin view
    def provider_view(self, provider_id: str) -> dict[str, Any]:
        spec = self.providers[provider_id]
        models = [m for m in self.models.values() if m.provider_id == provider_id]
        return {
            "id": spec.id,
            "name": spec.name,
            "kind": spec.kind,
            "is_mock": spec.is_mock,
            "is_local": spec.is_local,
            "aggregator": spec.aggregator,
            "custom": provider_id in self.custom,
            "base_url": None if spec.is_mock else spec.base_url,
            "website": spec.website,
            "models": len(models),
            "models_available": sum(1 for m in models if m.id not in self.unavailable and m.id not in self.disabled_models),
            # Hidden because the provider answered "not found"; switching one on in Models tries it again.
            "retired": sorted(m.split("/", 1)[1] for m in self.retired_ids() if m.startswith(f"{provider_id}/")),
            "keys": [k.public() for k in self.keys.keys(provider_id)],
            "health": health.snapshot(provider_id),
            "discovery": self.discovery_info.get(provider_id),
            "simulator": {
                "outage": self.mock_runtime.outage.get(provider_id, False),
                "failure_rate": round(self.mock_runtime.rate(provider_id), 3),
                "reject_key": self.mock_runtime.rejected_key.get(provider_id, False),
            } if spec.is_mock else None,
        }


registry = Registry()
