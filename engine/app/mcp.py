"""A small client for remote MCP servers (Model Context Protocol, Streamable HTTP transport).

Apps in Lumisk are MCP servers a member connects by URL (plus a token when the server needs one). The
agent can then call their tools. Every connection goes through the same guard as reading web pages: https
only, standard port, and the host must resolve to public addresses only (no localhost, no private
networks, no cloud metadata service), so a URL can't be used to reach the server's own network.
Each call is stateless: initialize, then the request, so no session has to be kept between agent steps.
"""
from __future__ import annotations

import itertools
import json
from typing import Any

import httpx

from . import web
from .config import settings

PROTOCOL = "2025-06-18"
MAX_BYTES = 1_000_000
TIMEOUT = httpx.Timeout(connect=8.0, read=120.0, write=20.0, pool=8.0)  # making a video or uploading one takes a while
_ids = itertools.count(1)


class McpError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class McpNeedsSignIn(McpError):
    """The app wants a (new) sign-in. `challenge` is its WWW-Authenticate header."""

    def __init__(self, message: str, challenge: str = ""):
        super().__init__(message)
        self.challenge = challenge[:2_000]


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(verify=web.certificates(), follow_redirects=False, trust_env=False, timeout=TIMEOUT)


async def _target(url: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    """(request URL to the checked IP, Host header, TLS name) for a public https URL."""
    try:
        scheme, host, port, target = web._parse(url)  # noqa: SLF001 - the shared URL guard
        if scheme != "https":
            raise McpError("Apps must use an https:// address.")
        ip = await web.resolve_public(host, port)
    except web.FetchError as exc:
        raise McpError(exc.message) from None
    ip_host = f"[{ip}]" if ":" in ip else ip
    return f"https://{ip_host}{target}", {"Host": host}, {"sni_hostname": host}


def _parse_body(resp_text: str, ctype: str, want_id: int | None) -> dict[str, Any] | None:
    if "text/event-stream" in ctype:
        for line in resp_text.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                obj = json.loads(line[5:].strip())
            except ValueError:
                continue
            if isinstance(obj, dict) and (want_id is None or obj.get("id") == want_id):
                return obj
        return None
    if not resp_text.strip():
        return None
    try:
        obj = json.loads(resp_text)
    except ValueError:
        raise McpError("The app sent a reply that isn't valid JSON.") from None
    if isinstance(obj, list):
        obj = next((o for o in obj if isinstance(o, dict) and o.get("id") == want_id), None)
    return obj if isinstance(obj, dict) else None


async def _send(http: httpx.AsyncClient, url: str, token: str | None, session: str | None, method: str,
                params: dict[str, Any] | None, notify: bool = False) -> tuple[Any, str | None]:
    request_url, host, ext = await _target(url)
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": PROTOCOL, "User-Agent": f"{settings.brand_name}-apps/1.0", **host}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session:
        headers["Mcp-Session-Id"] = session
    msg_id = None if notify else next(_ids)
    payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        payload["params"] = params
    if msg_id is not None:
        payload["id"] = msg_id
    try:
        async with http.stream("POST", request_url, json=payload, headers=headers, extensions=ext) as resp:
            if resp.status_code == 401:
                raise McpNeedsSignIn("The app refused the connection: check its token.", resp.headers.get("www-authenticate", ""))
            if resp.status_code == 403:
                raise McpError("The app refused this: its token or your account there isn't allowed to do it.")
            if resp.status_code in (301, 302, 303, 307, 308):
                raise McpError("The app's address redirects somewhere else; use the final address.")
            if resp.status_code >= 400:
                raise McpError(f"The app answered with an error ({resp.status_code}).")
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise McpError("The app's reply was too large.")
                chunks.append(chunk)
                if "text/event-stream" in resp.headers.get("content-type", "") and b'"id"' in chunk and not notify:
                    text = b"".join(chunks).decode(errors="replace")
                    if _parse_body(text, "text/event-stream", msg_id) is not None:
                        break  # got our answer; servers may keep the stream open
            new_session = resp.headers.get("mcp-session-id") or session
            body = b"".join(chunks).decode(errors="replace")
            ctype = resp.headers.get("content-type", "")
    except httpx.TimeoutException:
        raise McpError("The app took too long to answer.") from None
    except httpx.HTTPError:
        raise McpError("The app couldn't be reached.") from None
    if notify:
        return None, new_session
    obj = _parse_body(body, ctype, msg_id)
    if obj is None:
        raise McpError("The app didn't answer the request.")
    if obj.get("error"):
        err = obj["error"]
        raise McpError(f"The app reported an error: {str(err.get('message') if isinstance(err, dict) else err)[:200]}")
    return obj.get("result"), new_session


async def _open(http: httpx.AsyncClient, url: str, token: str | None) -> str | None:
    result, session = await _send(http, url, token, None, "initialize", {
        "protocolVersion": PROTOCOL, "capabilities": {},
        "clientInfo": {"name": settings.brand_name, "version": "1.0"},
    })
    if not isinstance(result, dict):
        raise McpError("That address doesn't look like an MCP server.")
    await _send(http, url, token, session, "notifications/initialized", None, notify=True)
    return session


async def list_tools(url: str, token: str | None) -> list[dict[str, Any]]:
    async with _client() as http:
        session = await _open(http, url, token)
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(6):
            result, session = await _send(http, url, token, session, "tools/list", {"cursor": cursor} if cursor else {})
            for t in (result or {}).get("tools") or []:
                if isinstance(t, dict) and t.get("name"):
                    hints = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
                    tools.append({"name": str(t["name"])[:80], "description": str(t.get("description") or "")[:400],
                                  "schema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {},
                                  "read_only": hints.get("readOnlyHint") if isinstance(hints.get("readOnlyHint"), bool) else None})
            cursor = (result or {}).get("nextCursor")
            if not cursor or len(tools) >= 200:
                break
        return tools[:200]


async def call_tool(url: str, token: str | None, name: str, arguments: dict[str, Any]) -> tuple[bool, str]:
    """(ok, text of the result)."""
    async with _client() as http:
        session = await _open(http, url, token)
        result, _ = await _send(http, url, token, session, "tools/call", {"name": name, "arguments": arguments})
    result = result or {}
    parts: list[str] = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
        elif item.get("type") == "resource" and isinstance(item.get("resource"), dict):
            parts.append(str(item["resource"].get("text") or f"[resource {item['resource'].get('uri', '')}]"))
        else:
            parts.append(f"[{item.get('type', 'content')} omitted]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"])[:20_000])
    return not bool(result.get("isError")), "\n".join(parts)[:40_000] or "(no output)"


def schema_hint(schema: dict[str, Any], detail: bool = False) -> str:
    """A compact view of a tool's arguments for the agent: name:type (required marked *); with `detail`, choices and notes."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or not props:
        return "{}"
    required = set(schema.get("required") or [])
    items = []
    first = sorted(props.items(), key=lambda kv: kv[0] not in required)
    for key, spec in first[:16]:
        kind = spec.get("type", "any") if isinstance(spec, dict) else "any"
        note = ""
        if detail and isinstance(spec, dict):
            if isinstance(spec.get("enum"), list):
                note = " (" + "|".join(str(x) for x in spec["enum"][:8]) + ")"
            elif spec.get("description"):
                note = " (" + " ".join(str(spec["description"]).split())[:70] + ")"
        items.append(f"{key}{'*' if key in required else ''}: {kind}{note}")
    return "{" + ", ".join(items) + "}"
