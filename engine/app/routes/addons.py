"""Skills, GitHub repositories and Apps (MCP servers): what a member can plug into the engine.

Skills: built-in ones can be switched off (User.prefs["skills_off"]); members add their own or import a
SKILL.md from GitHub. Repos: public GitHub repositories, read when attached to a message. Apps: remote
MCP servers whose tools the agent can call; their tokens are stored encrypted and never sent back.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import apps as app_lib
from .. import github, mcp, mcp_oauth
from ..db import get_session
from ..deps import load_user, require_member, require_user
from ..engine import skills as skill_lib
from ..engine.classifier import SLASH_COMMANDS
from ..errors import ApiError
from ..models import AppConnection, AppSignIn, RepoLink, Skill, User, utcnow
from ..providers.registry import registry
from ..ratelimit import limiter
from ..security import decrypt_secret, encrypt_secret, token_hash
from .projects import _check_policy
from .signin import live_env

router = APIRouter(tags=["addons"])

MAX_SKILLS = 50
MAX_REPOS = 20
MAX_APPS = 25
SIGN_IN_TTL = timedelta(minutes=15)


def _iso(value: Any) -> str | None:
    return value.isoformat() + "Z" if value else None


async def _github_quota(user: User) -> None:
    ok, _ = await limiter.hit(f"github:{user.id}", 40, 3_600)
    if not ok:
        raise ApiError(429, "rate_limited", "Too many GitHub requests this hour. Try again later.")


# ------------------------------------------------------------------ skills
class SkillIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=10, max_length=400)
    instructions: str = Field(min_length=20, max_length=skill_lib.MAX_INSTRUCTIONS)


class SkillPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, min_length=10, max_length=400)
    instructions: str | None = Field(default=None, min_length=20, max_length=skill_lib.MAX_INSTRUCTIONS)
    enabled: bool | None = None


class ImportIn(BaseModel):
    url: str = Field(min_length=10, max_length=400)


class ToggleIn(BaseModel):
    enabled: bool


def skill_public(s: Skill) -> dict[str, Any]:
    return {"id": s.id, "slug": s.slug, "name": s.name, "description": s.description, "instructions": s.instructions,
            "enabled": s.enabled, "source_url": s.source_url or None, "builtin": False, "created_at": _iso(s.created_at)}


async def _free_slug(session: AsyncSession, user: User, name: str) -> str:
    base = skill_lib.slugify(name)
    taken = set((await session.execute(select(Skill.slug).where(Skill.user_id == user.id))).scalars().all())
    taken |= set(skill_lib.BUILTIN_BY_SLUG) | {c.lstrip("/") for c in SLASH_COMMANDS}
    slug, n = base, 2
    while slug in taken:
        slug = f"{base[:42]}-{n}"
        n += 1
    return slug


async def _count(session: AsyncSession, model: Any, user: User) -> int:
    return int(await session.scalar(select(func.count()).select_from(model).where(model.user_id == user.id)) or 0)


@router.get("/skills")
async def list_skills(user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    off = set((user.prefs or {}).get("skills_off") or [])
    builtin = [{"slug": s.slug, "name": s.name, "description": s.description, "instructions": s.instructions,
                "enabled": s.slug not in off, "builtin": True} for s in skill_lib.BUILTIN]
    own = [] if user.is_guest else (await session.execute(
        select(Skill).where(Skill.user_id == user.id).order_by(Skill.created_at))).scalars().all()
    return {"builtin": builtin, "custom": [skill_public(s) for s in own]}


async def _save_skill(session: AsyncSession, user: User, name: str, description: str, instructions: str,
                      source_url: str = "") -> Skill:
    if await _count(session, Skill, user) >= MAX_SKILLS:
        raise ApiError(400, "too_many", f"You can have up to {MAX_SKILLS} skills.")
    await _check_policy(f"{name}\n{description}\n{instructions}")
    skill = Skill(user_id=user.id, slug=await _free_slug(session, user, name), name=name.strip(),
                  description=description.strip(), instructions=instructions.strip(), source_url=source_url)
    session.add(skill)
    await session.commit()
    return skill


@router.post("/skills")
async def create_skill(body: SkillIn, user: User = Depends(require_member),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    skill = await _save_skill(session, user, body.name, body.description, body.instructions)
    return {"skill": skill_public(skill)}


@router.post("/skills/import")
async def import_skill(body: ImportIn, user: User = Depends(require_member),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _github_quota(user)
    try:
        text = await github.fetch_skill(registry.http, body.url)
    except github.GitHubError as exc:
        raise ApiError(400, "github", exc.message) from None
    parsed = skill_lib.parse_skill_md(text)
    if len(parsed["instructions"]) < 20:
        raise ApiError(400, "invalid_skill", "That file has no instructions to use.")
    name = parsed["name"] or body.url.rstrip("/").rsplit("/", 2)[-2]
    description = parsed["description"] or f"Imported from {body.url[:200]}"
    skill = await _save_skill(session, user, name[:80], description[:400], parsed["instructions"], body.url[:400])
    return {"skill": skill_public(skill)}


async def _own_skill(session: AsyncSession, skill_id: str, user: User) -> Skill:
    skill = await session.get(Skill, skill_id)
    if skill is None or skill.user_id != user.id:
        raise ApiError(404, "not_found", "Skill not found.")
    return skill


@router.patch("/skills/{skill_id}")
async def update_skill(skill_id: str, body: SkillPatch, user: User = Depends(require_member),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    skill = await _own_skill(session, skill_id, user)
    if body.name is not None or body.description is not None or body.instructions is not None:
        await _check_policy(f"{body.name or ''}\n{body.description or ''}\n{body.instructions or ''}")
    for field in ("name", "description", "instructions"):
        value = getattr(body, field)
        if value is not None:
            setattr(skill, field, value.strip())
    if body.enabled is not None:
        skill.enabled = body.enabled
    await session.commit()
    return {"skill": skill_public(skill)}


@router.delete("/skills/{skill_id}")
async def delete_skill(skill_id: str, user: User = Depends(require_member),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await session.delete(await _own_skill(session, skill_id, user))
    await session.commit()
    return {"ok": True}


@router.put("/skills/builtin/{slug}")
async def toggle_builtin(slug: str, body: ToggleIn, user: User = Depends(require_member),
                         session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if slug not in skill_lib.BUILTIN_BY_SLUG:
        raise ApiError(404, "not_found", "Skill not found.")
    prefs = dict(user.prefs or {})  # a new dict, so SQLAlchemy sees the JSON change
    off = set(prefs.get("skills_off") or [])
    (off.discard if body.enabled else off.add)(slug)
    prefs["skills_off"] = sorted(off)
    user.prefs = prefs
    await session.commit()
    return {"ok": True, "enabled": body.enabled}


# ------------------------------------------------------------------ GitHub repositories
class RepoIn(BaseModel):
    url: str = Field(min_length=3, max_length=300)


def repo_public(r: RepoLink) -> dict[str, Any]:
    return {"id": r.id, "owner": r.owner, "repo": r.repo, "full_name": f"{r.owner}/{r.repo}", "branch": r.branch,
            "description": r.description, "language": r.language, "stars": r.stars, "files": len(r.files or []),
            "url": f"https://github.com/{r.owner}/{r.repo}", "synced_at": _iso(r.synced_at),
            "created_at": _iso(r.created_at)}


def _apply(link: RepoLink, data: dict[str, Any]) -> None:
    link.owner, link.repo, link.branch = data["owner"], data["repo"], data["branch"]
    link.description, link.language, link.stars = data["description"], data["language"], data["stars"]
    link.files, link.readme, link.synced_at = data["files"], data["readme"], utcnow()


@router.get("/repos")
async def list_repos(user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if user.is_guest:
        return {"repos": []}
    rows = (await session.execute(select(RepoLink).where(RepoLink.user_id == user.id)
                                  .order_by(RepoLink.created_at.desc()))).scalars().all()
    return {"repos": [repo_public(r) for r in rows], "token": bool(github.env("GITHUB_TOKEN").strip())}


@router.post("/repos")
async def add_repo(body: RepoIn, user: User = Depends(require_member),
                   session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if await _count(session, RepoLink, user) >= MAX_REPOS:
        raise ApiError(400, "too_many", f"You can connect up to {MAX_REPOS} repositories.")
    await _github_quota(user)
    try:
        owner, repo, branch = github.parse_repo(body.url)
        data = await github.fetch_repo(registry.http, owner, repo, branch)
    except github.GitHubError as exc:
        raise ApiError(400, "github", exc.message) from None
    exists = await session.scalar(select(RepoLink).where(
        RepoLink.user_id == user.id, func.lower(RepoLink.owner) == data["owner"].lower(),
        func.lower(RepoLink.repo) == data["repo"].lower(), RepoLink.branch == data["branch"]))
    if exists is not None:
        raise ApiError(400, "exists", f"{data['owner']}/{data['repo']} is already connected.")
    link = RepoLink(user_id=user.id)
    _apply(link, data)
    session.add(link)
    await session.commit()
    return {"repo": repo_public(link)}


async def _own_repo(session: AsyncSession, repo_id: str, user: User) -> RepoLink:
    link = await session.get(RepoLink, repo_id)
    if link is None or link.user_id != user.id:
        raise ApiError(404, "not_found", "Repository not found.")
    return link


@router.post("/repos/{repo_id}/sync")
async def sync_repo(repo_id: str, user: User = Depends(require_member),
                    session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    link = await _own_repo(session, repo_id, user)
    await _github_quota(user)
    try:
        _apply(link, await github.fetch_repo(registry.http, link.owner, link.repo, link.branch))
    except github.GitHubError as exc:
        raise ApiError(400, "github", exc.message) from None
    await session.commit()
    return {"repo": repo_public(link)}


@router.delete("/repos/{repo_id}")
async def delete_repo(repo_id: str, user: User = Depends(require_member),
                      session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await session.delete(await _own_repo(session, repo_id, user))
    await session.commit()
    return {"ok": True}


# ------------------------------------------------------------------ Apps (remote MCP servers)
class AppPatch(BaseModel):
    enabled: bool | None = None
    auto: bool | None = None  # send, post and create without asking each time


class AppIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    url: str = Field(min_length=10, max_length=400)
    token: str = Field(default="", max_length=2_000)


def app_public(a: AppConnection) -> dict[str, Any]:
    host = re.sub(r"^https?://", "", a.url).split("/")[0]
    return {"id": a.id, "name": a.name, "slug": a.slug, "host": host, "url": a.url, "has_token": bool(a.token_enc),
            "signed_in": bool(a.oauth_enc), "auto": bool(a.auto), "enabled": a.enabled, "status": a.status, "created_at": _iso(a.created_at),
            "tools": [{"name": t.get("name"), "description": t.get("description", ""), "asks": not app_lib.reads_only(t)}
                      for t in (a.tools or [])]}


async def _app_quota(user: User) -> None:
    ok, _ = await limiter.hit(f"apps-connect:{user.id}", 30, 3_600)
    if not ok:
        raise ApiError(429, "rate_limited", "Too many connection attempts this hour. Try again later.")


@router.get("/apps")
async def list_apps(user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    google = bool(live_env("GOOGLE_CLIENT_ID") and live_env("GOOGLE_CLIENT_SECRET"))
    catalog = [{**c, "ready": c["auth"] != "google" or google} for c in app_lib.CATALOG]
    if user.is_guest:
        return {"apps": [], "catalog": catalog}
    rows = (await session.execute(select(AppConnection).where(AppConnection.user_id == user.id)
                                  .order_by(AppConnection.created_at))).scalars().all()
    return {"apps": [app_public(a) for a in rows], "catalog": catalog, "redirect_uri": mcp_oauth.redirect_uri()}


@router.post("/apps")
async def add_app(body: AppIn, user: User = Depends(require_member),
                  session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if await _count(session, AppConnection, user) >= MAX_APPS:
        raise ApiError(400, "too_many", f"You can connect up to {MAX_APPS} apps.")
    await _app_quota(user)
    url = body.url.strip()
    token = body.token.strip() or None
    try:
        tools = await mcp.list_tools(url, token)
    except mcp.McpNeedsSignIn as exc:
        raise ApiError(400, "app_failed" if token else "needs_sign_in",
                       exc.message if token else "This app wants you to sign in.") from None
    except mcp.McpError as exc:
        raise ApiError(400, "app_failed", exc.message) from None
    app = await _connected(session, user, body.name, url, token, tools)
    await session.commit()
    return {"app": app_public(app)}


def _tools_status(tools: list[Any]) -> str:
    return f"Connected: {len(tools)} tool{'s' if len(tools) != 1 else ''}"


async def _connected(session: AsyncSession, user: User, name: str, url: str, token: str | None, tools: list[Any]) -> AppConnection:
    taken = set((await session.execute(select(AppConnection.slug).where(AppConnection.user_id == user.id))).scalars().all())
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30] or "app"
    slug, n = base, 2
    while slug in taken:
        slug = f"{base[:27]}_{n}"
        n += 1
    app = AppConnection(user_id=user.id, name=name.strip(), slug=slug, url=url, token_enc=encrypt_secret(token) if token else "",
                        tools=tools, status=_tools_status(tools))
    session.add(app)
    return app


# ------------------------------------------------------------------ signing in to an app
class AppSignInIn(BaseModel):
    """An app from the list (`id`), any other server (`name` + `url`), or one that is connected already (`app_id`)."""
    id: str = Field(default="", max_length=40)
    app_id: str = Field(default="", max_length=32)
    name: str = Field(default="", max_length=60)
    url: str = Field(default="", max_length=400)
    client_id: str = Field(default="", max_length=300)
    client_secret: str = Field(default="", max_length=500)


@router.post("/apps/signin")
async def sign_in_to_app(body: AppSignInIn, user: User = Depends(require_member),
                         session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Prepare the sign-in. Returns the service's own page to send the member to, or the app when it needs no sign-in."""
    entry = next((c for c in app_lib.CATALOG if c["id"] == body.id), None)
    again = await _own_app(session, body.app_id, user) if body.app_id else None
    name, url = (again.name, again.url) if again else (entry["name"], entry["url"]) if entry else (body.name.strip(), body.url.strip())
    if len(name) < 2 or not url:
        raise ApiError(400, "invalid_request", "Give the app a name and its address.")
    if again is None and await _count(session, AppConnection, user) >= MAX_APPS:
        raise ApiError(400, "too_many", f"You can connect up to {MAX_APPS} apps.")
    await _app_quota(user)
    client_id, client_secret = body.client_id.strip(), body.client_secret.strip()
    google = bool(entry and entry["auth"] == "google") or re.match(r"https://[a-z]+mcp\.googleapis\.com/", url) is not None
    if google and not client_id:
        client_id, client_secret = live_env("GOOGLE_CLIENT_ID"), live_env("GOOGLE_CLIENT_SECRET")
        if not (client_id and client_secret):
            raise ApiError(400, "needs_client", "Google only lets in apps registered with it: a Google client ID is needed first.")
    try:
        challenge: dict[str, str] = {}
        try:
            tools = await mcp.list_tools(url, None)
            if again is None and tools and not google:
                app = await _connected(session, user, name, url, None, tools)
                await session.commit()
                return {"app": app_public(app)}
        except mcp.McpNeedsSignIn as exc:
            challenge = mcp_oauth.challenge_of(exc.challenge)
        except mcp.McpError:
            pass  # some servers answer an unknown caller with another error: the sign-in itself will tell
        sign_in, service = await mcp_oauth.discover(url, challenge)
        await mcp_oauth.register(sign_in, service, client_id, client_secret)
        page, state = mcp_oauth.start(sign_in)
    except mcp_oauth.NeedsClient as exc:
        raise ApiError(400, "needs_client", exc.message) from None
    except mcp.McpError as exc:
        raise ApiError(400, "app_failed", exc.message) from None
    sign_in.extra = {"name": name, "url": url, "app_id": again.id if again else ""}
    await session.execute(delete(AppSignIn).where(AppSignIn.created_at < utcnow() - SIGN_IN_TTL))
    session.add(AppSignIn(id=token_hash(state), user_id=user.id, data_enc=encrypt_secret(sign_in.dump())))
    await session.commit()
    return {"url": page}


@router.get("/apps/signin/callback")
async def app_signed_in(request: Request, code: str | None = Query(default=None, max_length=4_000),
                        state: str | None = Query(default=None, max_length=200), error: str | None = Query(default=None, max_length=200),
                        iss: str | None = Query(default=None, max_length=400), session: AsyncSession = Depends(get_session)) -> Response:
    """The service sent the member back. The state is theirs alone: it was stored for the account that started this."""
    def back(problem: str) -> Response:
        return RedirectResponse(f"/plugins?app_error={problem}#apps", status_code=302)

    user = await load_user(request, session)
    if user is None or user.is_guest:
        return RedirectResponse("/login?next=/plugins", status_code=302)
    row = await session.get(AppSignIn, token_hash(state)) if state else None
    if row is None or row.user_id != user.id:
        return back("expired")
    raw, started = decrypt_secret(row.data_enc), row.created_at
    await session.delete(row)  # works once
    await session.commit()
    if error or not code:
        return back("cancelled")
    if not raw or started < utcnow() - SIGN_IN_TTL:
        return back("expired")
    sign_in = mcp_oauth.SignIn.load(raw)
    about, sign_in.extra = sign_in.extra, {}
    try:
        token = await mcp_oauth.finish(sign_in, code, iss)
        tools = await mcp.list_tools(about["url"], token)
    except mcp.McpError:
        return back("refused")
    app = await session.get(AppConnection, about.get("app_id") or "-")
    if app is None or app.user_id != user.id:
        app = await _connected(session, user, about["name"], about["url"], token, tools)
    app.token_enc, app.oauth_enc = encrypt_secret(token), encrypt_secret(sign_in.dump())
    app.tools, app.status, app.enabled = tools, _tools_status(tools), True
    await session.commit()
    return RedirectResponse(f"/plugins?connected={quote(app.name)}#apps", status_code=302)


async def _own_app(session: AsyncSession, app_id: str, user: User) -> AppConnection:
    app = await session.get(AppConnection, app_id)
    if app is None or app.user_id != user.id:
        raise ApiError(404, "not_found", "App not found.")
    return app


@router.post("/apps/{app_id}/refresh")
async def refresh_app(app_id: str, user: User = Depends(require_member),
                      session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    app = await _own_app(session, app_id, user)
    await _app_quota(user)
    try:
        token = await app_lib.fresh_token(app.id)
        await session.refresh(app)  # a renewed token was saved
        app.tools = await mcp.list_tools(app.url, token)
        app.status = _tools_status(app.tools)
    except mcp.McpNeedsSignIn as exc:
        app.status = "Sign in again to keep using this app." if app.oauth_enc else exc.message[:200]
    except mcp.McpError as exc:
        app.status = exc.message[:200]
    await session.commit()
    return {"app": app_public(app)}


@router.patch("/apps/{app_id}")
async def toggle_app(app_id: str, body: AppPatch, user: User = Depends(require_member),
                     session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    app = await _own_app(session, app_id, user)
    if body.enabled is not None:
        app.enabled = body.enabled
    if body.auto is not None:
        app.auto = body.auto
    await session.commit()
    return {"app": app_public(app)}


@router.delete("/apps/{app_id}")
async def delete_app(app_id: str, user: User = Depends(require_member),
                     session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await session.delete(await _own_app(session, app_id, user))
    await session.commit()
    return {"ok": True}
