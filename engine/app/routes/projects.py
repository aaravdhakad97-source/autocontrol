"""Projects (folders of chats with shared instructions and knowledge) and the Library (what you made).

Every chat in a project reads the project's instructions and documents. Documents come from an
uploaded file's extracted text or from pasted text, and reach the models framed as data.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import moderation
from ..db import get_session
from ..deps import require_member, require_user
from ..errors import ApiError
from ..models import Conversation, Message, Project, ProjectDoc, Upload, User, utcnow
from ..providers.registry import registry
from .conversations import conv_public

router = APIRouter(tags=["projects"])

MAX_PROJECTS = 100
MAX_DOCS = 30
MAX_DOC_CHARS = 200_000
MAX_PROJECT_CHARS = 600_000  # all of a project's documents together
INSTRUCTIONS_MAX = 8_000
CONTEXT_CHARS = 60_000  # how much project knowledge one request carries


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=INSTRUCTIONS_MAX)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    instructions: str | None = Field(default=None, max_length=INSTRUCTIONS_MAX)
    starred: bool | None = None


class DocIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, max_length=MAX_DOC_CHARS)
    file_id: str | None = Field(default=None, max_length=32)


def _iso(value: Any) -> str | None:
    return value.isoformat() + "Z" if value else None


def project_public(p: Project, chats: int = 0, docs: int = 0) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "description": p.description, "instructions": p.instructions,
            "starred": p.starred, "chats": chats, "docs": docs,
            "created_at": _iso(p.created_at), "updated_at": _iso(p.updated_at)}


def doc_public(d: ProjectDoc) -> dict[str, Any]:
    return {"id": d.id, "name": d.name, "size": d.size, "created_at": _iso(d.created_at)}


async def owned_project(session: AsyncSession, project_id: str, user: User) -> Project:
    project = await session.get(Project, project_id)
    if project is None or project.user_id != user.id:
        raise ApiError(404, "not_found", "Project not found.")
    return project


async def _check_policy(text: str) -> None:
    if not text.strip():
        return
    verdict = await moderation.check(
        text, openai_key=(registry.keys.acquire("openai").secret if registry.keys.has_usable("openai") else None),
        http=registry.http)
    if not verdict.allowed:
        raise ApiError(400, "blocked", "This goes against our usage policy, so it wasn't saved.")


@router.get("/projects")
async def list_projects(user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.execute(select(Project).where(Project.user_id == user.id)
                                  .order_by(Project.starred.desc(), Project.updated_at.desc()))).scalars().all()
    ids = [p.id for p in rows]
    chats = dict((await session.execute(select(Conversation.project_id, func.count()).where(
        Conversation.project_id.in_(ids)).group_by(Conversation.project_id))).all()) if ids else {}
    docs = dict((await session.execute(select(ProjectDoc.project_id, func.count()).where(
        ProjectDoc.project_id.in_(ids)).group_by(ProjectDoc.project_id))).all()) if ids else {}
    return {"projects": [project_public(p, chats.get(p.id, 0), docs.get(p.id, 0)) for p in rows]}


@router.post("/projects")
async def create_project(body: ProjectIn, user: User = Depends(require_member),
                         session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    count = await session.scalar(select(func.count()).select_from(Project).where(Project.user_id == user.id))
    if (count or 0) >= MAX_PROJECTS:
        raise ApiError(400, "too_many", f"You can have up to {MAX_PROJECTS} projects.")
    await _check_policy(body.instructions)
    project = Project(user_id=user.id, name=body.name.strip(), description=body.description.strip(),
                      instructions=body.instructions.strip())
    session.add(project)
    await session.commit()
    return {"project": project_public(project)}


@router.get("/projects/{project_id}")
async def get_project(project_id: str, user: User = Depends(require_user),
                      session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    project = await owned_project(session, project_id, user)
    docs = (await session.execute(select(ProjectDoc).where(ProjectDoc.project_id == project.id)
                                  .order_by(ProjectDoc.created_at))).scalars().all()
    chats = (await session.execute(select(Conversation).where(Conversation.project_id == project.id)
                                   .order_by(Conversation.updated_at.desc()).limit(200))).scalars().all()
    return {"project": project_public(project, len(chats), len(docs)), "docs": [doc_public(d) for d in docs],
            "conversations": [conv_public(c) for c in chats]}


@router.patch("/projects/{project_id}")
async def patch_project(project_id: str, body: ProjectPatch, user: User = Depends(require_member),
                        session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    project = await owned_project(session, project_id, user)
    if body.name is not None:
        project.name = body.name.strip()
    if body.description is not None:
        project.description = body.description.strip()
    if body.instructions is not None:
        await _check_policy(body.instructions)
        project.instructions = body.instructions.strip()
    if body.starred is not None:
        project.starred = body.starred
    project.updated_at = utcnow()
    await session.commit()
    return {"project": project_public(project)}


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str, user: User = Depends(require_member),
                         session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    """Deletes the project and its documents. Its chats stay, back in your chat list."""
    project = await owned_project(session, project_id, user)
    await session.execute(update(Conversation).where(Conversation.project_id == project.id).values(project_id=None))
    await session.delete(project)
    await session.commit()
    return {"ok": True}


@router.post("/projects/{project_id}/docs")
async def add_doc(project_id: str, body: DocIn, user: User = Depends(require_member),
                  session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    project = await owned_project(session, project_id, user)
    docs = (await session.execute(select(ProjectDoc.size).where(ProjectDoc.project_id == project.id))).scalars().all()
    if len(docs) >= MAX_DOCS:
        raise ApiError(400, "too_many", f"A project holds up to {MAX_DOCS} documents.")
    if body.file_id:
        upload = await session.get(Upload, body.file_id)
        if upload is None or upload.user_id != user.id:
            raise ApiError(404, "not_found", "File not found.")
        if not (upload.text or "").strip():
            raise ApiError(400, "no_text", "That file has no readable text (images can't be project knowledge yet).")
        name, content = (body.name or upload.name), upload.text or ""
    elif body.content and body.content.strip():
        name, content = (body.name or "Pasted text"), body.content
    else:
        raise ApiError(400, "empty", "Add a file or paste some text.")
    content = content[:MAX_DOC_CHARS]
    if sum(docs) + len(content) > MAX_PROJECT_CHARS:
        raise ApiError(400, "too_large", "This project's knowledge is full. Remove a document first.")
    await _check_policy(content[:20_000])
    doc = ProjectDoc(project_id=project.id, name=name.strip()[:200] or "Document", content=content, size=len(content))
    session.add(doc)
    project.updated_at = utcnow()
    await session.commit()
    return {"doc": doc_public(doc)}


@router.delete("/projects/{project_id}/docs/{doc_id}")
async def delete_doc(project_id: str, doc_id: str, user: User = Depends(require_member),
                     session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    project = await owned_project(session, project_id, user)
    doc = await session.get(ProjectDoc, doc_id)
    if doc is None or doc.project_id != project.id:
        raise ApiError(404, "not_found", "Document not found.")
    await session.delete(doc)
    await session.commit()
    return {"ok": True}


async def project_context(session: AsyncSession, project_id: str | None) -> tuple[Project | None, list[ProjectDoc]]:
    """A chat's project and its documents (for the request), or (None, [])."""
    if not project_id:
        return None, []
    project = await session.get(Project, project_id)
    if project is None:
        return None, []
    docs = (await session.execute(select(ProjectDoc).where(ProjectDoc.project_id == project.id)
                                  .order_by(ProjectDoc.created_at))).scalars().all()
    return project, list(docs)


# ------------------------------------------------------------------ library
@router.get("/library")
async def library(kind: str | None = Query(default=None, pattern="^(website|image|files)$"),
                  user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Everything the models made for you: websites, images and agent projects, newest first."""
    rows = (await session.execute(
        select(Message, Conversation.title).join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == user.id, Conversation.temporary.is_(False), Message.role == "assistant")
        .order_by(Message.created_at.desc()).limit(600)
    )).all()
    items: list[dict[str, Any]] = []
    for msg, title in rows:
        meta = msg.meta or {}
        base = {"conversation_id": msg.conversation_id, "message_id": msg.id, "chat": title,
                "created_at": _iso(msg.created_at)}
        artifact = meta.get("artifact") or {}
        if artifact.get("type") == "website":
            items.append({**base, "kind": "website", "title": artifact.get("title") or "Website"})
        for image in meta.get("images") or []:
            items.append({**base, "kind": "image", "title": image.get("alt") or "Image", "url": image.get("url")})
        agent = meta.get("agent") or {}
        files = [f for f in agent.get("files") or [] if not f.get("dir")]
        if files:
            items.append({**base, "kind": "files", "title": f"{len(files)} file{'s' if len(files) != 1 else ''} from Agent mode",
                          "files": [f.get("path") for f in files[:8]]})
    if kind:
        items = [i for i in items if i["kind"] == kind]
    return {"items": items[:300]}
