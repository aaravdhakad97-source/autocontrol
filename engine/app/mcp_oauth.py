"""Signing in to an app (MCP server): the authorization part of the Model Context Protocol.

The app's server says who signs its users in (RFC 9728), that service says where (RFC 8414), Lumisk registers itself
there when it may (RFC 7591), and the member signs in on that service's own page: Lumisk never sees their password.
Always with PKCE (S256) and with the app's address as the `resource`, so a token only works for that app. Every
address goes through the same guard as reading web pages: https, public hosts only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import quote, urlencode, urljoin, urlsplit

import httpx

from . import mcp
from .config import settings

MAX_JSON = 300_000


class NeedsClient(mcp.McpError):
    """The service only accepts apps that were registered with it by hand: a client id is needed first."""


@dataclass
class SignIn:
    """What it takes to sign in and stay signed in. Kept encrypted: it holds the refresh token."""

    resource: str
    issuer: str
    authorize_url: str
    token_url: str
    client_id: str = ""
    client_secret: str = ""
    auth_method: str = "none"  # none | client_secret_post | client_secret_basic
    scope: str = ""
    verifier: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0
    redirect_uri: str = ""
    own_client: bool = False  # the member's or the server's own client id, not one from registering
    extra: dict[str, str] = field(default_factory=dict)

    def dump(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def load(cls, raw: str) -> "SignIn":
        return cls(**json.loads(raw))


def redirect_uri() -> str:
    return f"{settings.public_url.rstrip('/')}/api/engine/apps/signin/callback"


async def _call(method: str, url: str, *, form: dict[str, str] | None = None, body: dict[str, Any] | None = None,
                headers: dict[str, str] | None = None) -> tuple[int, Any]:
    """One request to a checked public https address. Returns (status, the JSON or None)."""
    for _ in range(3):
        target, host, ext = await mcp._target(url)  # noqa: SLF001 - the shared guard
        try:
            async with mcp._client() as http:  # noqa: SLF001
                async with http.stream(method, target, data=form, json=body, extensions=ext, headers={
                    "Accept": "application/json", "User-Agent": f"{settings.brand_name}-apps/1.0",
                    "MCP-Protocol-Version": mcp.PROTOCOL, **(headers or {}), **host}) as resp:
                    if method == "GET" and resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                        url = urljoin(url, resp.headers["location"])
                        continue
                    raw = b""
                    async for chunk in resp.aiter_bytes():
                        raw += chunk
                        if len(raw) > MAX_JSON:
                            return resp.status_code, None
                    try:
                        return resp.status_code, json.loads(raw)
                    except ValueError:
                        return resp.status_code, None
        except httpx.TimeoutException:
            raise mcp.McpError("The sign-in service took too long to answer.") from None
        except httpx.HTTPError:
            raise mcp.McpError("The sign-in service couldn't be reached.") from None
    return 0, None


async def _document(urls: list[str]) -> dict[str, Any] | None:
    for url in dict.fromkeys(urls):
        try:
            status, data = await _call("GET", url)
        except mcp.McpError:
            continue
        if status == 200 and isinstance(data, dict):
            return data
    return None


def _https(url: Any) -> str:
    text = str(url or "")
    parts = urlsplit(text)
    if parts.scheme != "https" or not parts.netloc or parts.username:
        raise mcp.McpError("The app's sign-in page has an address Lumisk can't trust.")
    return text


def challenge_of(header: str) -> dict[str, str]:
    """resource_metadata and scope from a WWW-Authenticate header."""
    return {m.group(1).lower(): m.group(2) if m.group(2) is not None else m.group(3)
            for m in re.finditer(r'\b(resource_metadata|scope)\s*=\s*(?:"([^"]*)"|([^\s,]+))', header or "", re.I)}


async def discover(url: str, challenge: dict[str, str] | None = None) -> tuple[SignIn, dict[str, Any]]:
    """Where to sign in for this app. Returns (what is known so far, the service's own description)."""
    parts = urlsplit(url)
    origin, path = f"https://{parts.netloc}", parts.path.rstrip("/")
    challenge = challenge or {}
    hint = challenge.get("resource_metadata", "")
    about = await _document(([hint] if hint else []) + [f"{origin}/.well-known/oauth-protected-resource{path}",
                                                        f"{origin}/.well-known/oauth-protected-resource"]) or {}
    resource = str(about.get("resource") or "")
    if urlsplit(resource).netloc.lower() != parts.netloc.lower():
        resource = url  # someone else's address: a token for it must not come from here
    issuers = [str(x) for x in about.get("authorization_servers") or [] if str(x).startswith("https://")] or [origin]
    issuer = issuers[0]
    at = urlsplit(issuer)
    base, tail = f"https://{at.netloc}", at.path.rstrip("/")
    service = await _document([f"{base}/.well-known/oauth-authorization-server{tail}", f"{base}/.well-known/openid-configuration{tail}",
                               f"{base}{tail}/.well-known/openid-configuration"])
    if not service:
        raise mcp.McpError("This app needs a sign-in, but doesn't say where. If it gives you an access token, paste that instead.")
    if str(service.get("issuer") or "").rstrip("/") != issuer.rstrip("/"):
        raise mcp.McpError("The app's sign-in service doesn't match what the app says, so Lumisk stopped.")
    if "S256" not in (service.get("code_challenge_methods_supported") or []):
        raise mcp.McpError("The app's sign-in service doesn't support the protection Lumisk needs (PKCE).")
    scopes = challenge.get("scope") or " ".join(str(s) for s in about.get("scopes_supported") or [])
    if scopes and "offline_access" in (service.get("scopes_supported") or []) and "offline_access" not in scopes.split():
        scopes += " offline_access"  # so it stays signed in
    return SignIn(resource=resource, issuer=issuer, authorize_url=_https(service.get("authorization_endpoint")),
                  token_url=_https(service.get("token_endpoint")), scope=scopes, redirect_uri=redirect_uri()), service


def _method(service: dict[str, Any], has_secret: bool) -> str:
    offered = service.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
    for method in (("client_secret_post", "client_secret_basic") if has_secret else ("none", "client_secret_post", "client_secret_basic")):
        if method in offered:
            return method
    return "client_secret_post" if has_secret else "none"


async def register(sign_in: SignIn, service: dict[str, Any], client_id: str = "", client_secret: str = "") -> None:
    """Fill in the client: the given one, or a new registration."""
    if client_id:
        sign_in.client_id, sign_in.client_secret, sign_in.own_client = client_id, client_secret, True
        sign_in.auth_method = _method(service, bool(client_secret))
        return
    if not service.get("registration_endpoint"):
        raise NeedsClient(f"{urlsplit(sign_in.issuer).netloc} only lets in apps that are registered with it first.")
    method = _method(service, False)
    status, data = await _call("POST", _https(service["registration_endpoint"]), body={
        "client_name": settings.brand_name, "redirect_uris": [sign_in.redirect_uri], "response_types": ["code"],
        "grant_types": ["authorization_code", "refresh_token"], "token_endpoint_auth_method": method,
        "application_type": "web" if sign_in.redirect_uri.startswith("https://") else "native"})
    if status not in (200, 201) or not isinstance(data, dict) or not data.get("client_id"):
        raise NeedsClient(f"{urlsplit(sign_in.issuer).netloc} didn't accept {settings.brand_name} as a new app.")
    sign_in.client_id, sign_in.client_secret = str(data["client_id"]), str(data.get("client_secret") or "")
    sign_in.auth_method = str(data.get("token_endpoint_auth_method") or method)
    if sign_in.client_secret and sign_in.auth_method == "none":
        sign_in.auth_method = _method(service, True)


def start(sign_in: SignIn) -> tuple[str, str]:
    """(the page to send the member to, the state it comes back with). Keep sign_in until then."""
    state = secrets.token_urlsafe(32)
    sign_in.verifier = secrets.token_urlsafe(64)
    digest = base64.urlsafe_b64encode(hashlib.sha256(sign_in.verifier.encode()).digest()).decode().rstrip("=")
    params = {"response_type": "code", "client_id": sign_in.client_id, "redirect_uri": sign_in.redirect_uri, "state": state,
              "code_challenge": digest, "code_challenge_method": "S256", "resource": sign_in.resource}
    if sign_in.scope:
        params["scope"] = sign_in.scope
    if urlsplit(sign_in.issuer).netloc == "accounts.google.com":
        params.update(access_type="offline", prompt="consent")  # how Google hands out a refresh token
        params.pop("resource")
    joiner = "&" if "?" in sign_in.authorize_url else "?"
    return f"{sign_in.authorize_url}{joiner}{urlencode(params)}", state


async def _token(sign_in: SignIn, form: dict[str, str]) -> str:
    headers: dict[str, str] = {}
    if urlsplit(sign_in.issuer).netloc != "accounts.google.com":
        form["resource"] = sign_in.resource
    if sign_in.auth_method == "client_secret_basic" and sign_in.client_secret:
        pair = f"{quote(sign_in.client_id, safe='')}:{quote(sign_in.client_secret, safe='')}"
        headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
    else:
        form["client_id"] = sign_in.client_id
        if sign_in.client_secret:
            form["client_secret"] = sign_in.client_secret
    status, data = await _call("POST", sign_in.token_url, form=form, headers=headers)
    if status != 200 or not isinstance(data, dict) or not data.get("access_token"):
        raise mcp.McpNeedsSignIn("The app didn't accept the sign-in. Connect it again.")
    if data.get("refresh_token"):
        sign_in.refresh_token = str(data["refresh_token"])
    try:
        life = float(data.get("expires_in") or 0)
    except (TypeError, ValueError):
        life = 0
    sign_in.expires_at = time.time() + life if life > 0 else 0.0
    return str(data["access_token"])


async def finish(sign_in: SignIn, code: str, issuer: str | None = None) -> str:
    """The access token for a code the member came back with."""
    if issuer and issuer.rstrip("/") != sign_in.issuer.rstrip("/"):
        raise mcp.McpError("The sign-in came back from a different service, so Lumisk stopped.")
    token = await _token(sign_in, {"grant_type": "authorization_code", "code": code, "redirect_uri": sign_in.redirect_uri,
                                   "code_verifier": sign_in.verifier})
    sign_in.verifier = ""
    return token


async def refresh(sign_in: SignIn) -> str:
    if not sign_in.refresh_token:
        raise mcp.McpNeedsSignIn("The sign-in has run out. Connect the app again.")
    return await _token(sign_in, {"grant_type": "refresh_token", "refresh_token": sign_in.refresh_token})
