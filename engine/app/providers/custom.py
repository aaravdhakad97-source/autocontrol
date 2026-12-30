"""OpenAI-compatible providers an admin adds from the dashboard, with no code change or restart.

A custom provider is a name and a base URL. Its API keys go into the same encrypted key table
as every other dashboard key, so they are never shown again or written to logs. The base URL
must be https on a public address, or a server on this machine, where plain http is fine:
LM Studio, vLLM, llama.cpp, a LiteLLM proxy... Addresses on a private network are refused,
so the engine can't be used as a way into an internal network. The address is checked when
the provider is added, and the engine never follows redirects to another host.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .. import settings_store
from ..web import is_public_ip
from . import profiles
from .base import ProviderError, ProviderSpec

STORE_KEY = "custom_providers"
ID_PREFIX = "custom-"
MAX_PROVIDERS = 20
MAX_MODELS = 30
_LOOPBACK_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,199}$")

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class CustomProviderError(ValueError):
    """Something the admin can fix. The message is shown as is."""


def _ip_literal(host: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def is_loopback(host: str) -> bool:
    """This machine: the name localhost or a loopback address (127.0.0.0/8, ::1)."""
    host = host.lower().rstrip(".")
    if host in _LOOPBACK_NAMES:
        return True
    ip = _ip_literal(host)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip is not None and ip.is_loopback)


async def resolve(host: str, port: int) -> list[IPAddress]:
    """Every address a name resolves to (empty when it doesn't). Tests replace this."""
    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=5)
    except (OSError, asyncio.TimeoutError):
        return []
    out: list[IPAddress] = []
    for info in infos:
        ip = _ip_literal(str(info[4][0]).split("%")[0])
        if ip is not None:
            out.append(ip)
    return out


async def check_base_url(raw: str) -> tuple[str, bool]:
    """(normalised base URL, whether the server runs on this machine). Raises CustomProviderError."""
    url = raw.strip()
    if "://" not in url:
        raise CustomProviderError("Start the URL with https:// (or http:// for a server on this machine).")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise CustomProviderError("That URL isn't valid.") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise CustomProviderError("Start the URL with https:// (or http:// for a server on this machine).")
    if "@" in parts.netloc:
        raise CustomProviderError("Put the API key in the key field, not in the URL.")
    if parts.query or parts.fragment:
        raise CustomProviderError("Use the base URL only, without ?… or #… (for example https://api.example.com/v1).")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise CustomProviderError("That URL isn't valid.")
    literal = _ip_literal(host)
    if literal is not None:
        ascii_host = str(literal)
    else:
        try:
            ascii_host = host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            raise CustomProviderError("That URL isn't valid.") from None
    local = is_loopback(ascii_host)
    if not local:
        if scheme != "https":
            raise CustomProviderError(
                "Use https:// for a server on another machine. Plain http:// only works for this machine (localhost)."
            )
        addresses = [literal] if literal is not None else await resolve(ascii_host, port or 443)
        if not addresses:
            raise CustomProviderError(f"{ascii_host} couldn't be found. Check the address.")
        if not all(is_public_ip(a) for a in addresses):
            raise CustomProviderError(
                "That address is on a private network. Use a public https address, or run the server on this "
                "machine (localhost)."
            )
    path = re.sub(r"/+$", "", parts.path)
    for suffix in ("/chat/completions", "/completions", "/models"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
            break
    netloc = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, path, "", "")), local


def clean_name(raw: str) -> str:
    name = " ".join(raw.split())
    if not 2 <= len(name) <= 40:
        raise CustomProviderError("Give the provider a name of 2 to 40 characters.")
    return name


def clean_models(names: list[str]) -> list[str]:
    """Model names typed by the admin, for servers that don't list their models."""
    out: list[str] = []
    for raw in names:
        name = raw.strip()
        if not name or name in out:
            continue
        if not _MODEL_NAME.match(name):
            raise CustomProviderError(f"“{name[:40]}” doesn't look like a model name.")
        out.append(name)
    if len(out) > MAX_MODELS:
        raise CustomProviderError(f"Type at most {MAX_MODELS} model names.")
    return out


def new_id(name: str, taken: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24].strip("-") or "server"
    base = provider_id = f"{ID_PREFIX}{slug}"
    n = 2
    while provider_id in taken:
        provider_id = f"{base}-{n}"
        n += 1
    return provider_id


def records() -> list[dict[str, Any]]:
    stored = settings_store.get(STORE_KEY) or []
    return [r for r in stored if isinstance(r, dict) and str(r.get("id", "")).startswith(ID_PREFIX) and r.get("base_url")]


def build_spec(record: dict[str, Any]) -> ProviderSpec:
    """The provider as the registry runs it. Keys come from the key table: requires_key is set from
    them on every rebuild (a server without auth, like LM Studio, works with none)."""
    local = bool(record.get("local"))
    spec = ProviderSpec(
        id=record["id"], name=str(record.get("name") or record["id"]), kind="openai_compat",
        base_url=str(record["base_url"]), requires_key=False, discover=True, aggregator=True, is_local=local,
    )
    spec.models = [
        profiles.build_discovered(spec, {"id": name}, profiles.for_server(name, None, local) or profiles.fallback(name, local))
        for name in record.get("models") or []
    ]
    return spec


def explain(exc: ProviderError, local: bool) -> str:
    """Why the test request failed, in words an admin can act on. Never the raw response."""
    if exc.kind in ("auth", "forbidden"):
        return "The server rejected the API key."
    if exc.kind == "payment":
        return "The server says this account is out of credit."
    if exc.kind == "network":
        return "Couldn't connect to the server. Is it running?" if local else "Couldn't connect to the server. Check the address."
    if exc.kind == "timeout":
        return "The server didn't answer in time."
    if exc.kind == "not_found":
        return "The server has no /models route at this address. Check the base URL (it usually ends in /v1), or type the model names."
    if exc.kind == "rate_limit":
        return "The server is rate-limiting this key. Try again in a minute."
    return f"The server answered with an error ({exc.status or exc.kind})."
