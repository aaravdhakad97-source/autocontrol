"""Conversation history, search, pin/rename/delete, share links, exports and site downloads."""
from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import SessionLocal, get_session
from ..deps import require_user
from ..engine import site
from ..errors import ApiError
from ..models import Conversation, Message, Project, User, utcnow
from .files import delete_app_pictures

router = APIRouter(tags=["conversations"])
log = logging.getLogger("engine.conversations")


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    pinned: bool | None = None
    project_id: str | None = Field(default=None, max_length=32)  # "" takes the chat out of its project


def _iso(value: Any) -> str | None:
    return value.isoformat() + "Z" if value else None


def conv_public(conv: Conversation) -> dict[str, Any]:
    return {
        "id": conv.id,
        "title": conv.title,
        "mode": conv.mode,
        "pinned": conv.pinned,
        "share_id": conv.share_id,
        "project_id": conv.project_id,
        "temporary": conv.temporary,
        "created_at": _iso(conv.created_at),
        "updated_at": _iso(conv.updated_at),
    }


def message_public(msg: Message, public: bool = False) -> dict[str, Any]:
    meta = dict(msg.meta or {})
    if msg.role == "user" and meta.get("attachments"):
        meta["attachments"] = [{"name": a.get("name"), "size": a.get("size")} for a in meta["attachments"]]
    if public and msg.role == "user":
        # Uploads stay private on shared links: only their names are shown.
        shared = [*(meta.get("attachments") or []),
                  *({"name": f.get("name"), "size": f.get("size")} for f in meta.get("files") or []),
                  *({"name": i.get("name"), "size": None} for i in meta.get("image_files") or [])]
        meta = {"attachments": shared} if shared else {}
    elif public:  # shared links show the answer and which model wrote it, nothing internal
        meta = {k: meta[k] for k in ("model", "strategy_label", "artifact", "lanes", "images", "attachments") if k in meta}
    return {"id": msg.id, "role": msg.role, "content": msg.content, "meta": meta, "created_at": _iso(msg.created_at)}


TEMPORARY_HOURS = 24


async def delete_old_temporary(session: AsyncSession) -> int:
    """Temporary chats are deleted when the user leaves them; this catches the ones left open."""
    cutoff = utcnow() - timedelta(hours=TEMPORARY_HOURS)
    result = await session.execute(delete(Conversation).where(Conversation.temporary.is_(True), Conversation.updated_at < cutoff))
    await session.commit()
    return int(result.rowcount or 0)


async def temporary_chats_loop() -> None:
    while True:
        try:
            async with SessionLocal() as session:
                await delete_old_temporary(session)
                await delete_app_pictures(session)
        except Exception as exc:  # a locked database now is fine: the next hour tries again
            log.warning("Temporary chat cleanup failed: %s", type(exc).__name__)
        await asyncio.sleep(3600)


async def _owned(session: AsyncSession, conversation_id: str, user: User) -> Conversation:
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise ApiError(404, "not_found", "Conversation not found.")
    return conv


@router.get("/conversations")
async def list_conversations(
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=60, ge=1, le=200),
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    query = select(Conversation).where(Conversation.user_id == user.id, Conversation.temporary.is_(False))
    if q and q.strip():
        like = f"%{q.strip()}%"
        matching = select(Message.conversation_id).where(Message.content.ilike(like))
        query = query.where(or_(Conversation.title.ilike(like), Conversation.id.in_(matching)))
    query = query.order_by(Conversation.pinned.desc(), Conversation.updated_at.desc()).limit(limit)
    rows = (await session.execute(query)).scalars().all()
    return {"conversations": [conv_public(c) for c in rows]}


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, user: User = Depends(require_user),
                           session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    conv = await _owned(session, conversation_id, user)
    msgs = (await session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    )).scalars().all()
    return {"conversation": conv_public(conv), "messages": [message_public(m) for m in msgs]}


@router.patch("/conversations/{conversation_id}")
async def patch_conversation(conversation_id: str, body: ConversationPatch, user: User = Depends(require_user),
                             session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    conv = await _owned(session, conversation_id, user)
    if body.title is not None:
        conv.title = body.title.strip()[:200]
    if body.pinned is not None:
        conv.pinned = body.pinned
    if body.project_id is not None:
        if body.project_id:
            project = await session.get(Project, body.project_id)
            if project is None or project.user_id != user.id:
                raise ApiError(404, "not_found", "Project not found.")
        conv.project_id = body.project_id or None
    await session.commit()
    return {"conversation": conv_public(conv)}


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str, user: User = Depends(require_user),
                              session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    conv = await _owned(session, conversation_id, user)
    await session.delete(conv)
    await session.commit()
    return {"ok": True}


@router.post("/conversations/{conversation_id}/share")
async def share_conversation(conversation_id: str, user: User = Depends(require_user),
                             session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if user.is_guest:
        raise ApiError(403, "signup_required", "Create a free account to share conversations.")
    conv = await _owned(session, conversation_id, user)
    if conv.temporary:
        raise ApiError(400, "temporary_chat", "Temporary chats can't be shared.")
    if not conv.share_id:
        conv.share_id = secrets.token_urlsafe(12)
        await session.commit()
    return {"share_id": conv.share_id, "url": f"{settings.public_url}/share/{conv.share_id}"}


@router.delete("/conversations/{conversation_id}/share")
async def unshare_conversation(conversation_id: str, user: User = Depends(require_user),
                               session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    conv = await _owned(session, conversation_id, user)
    conv.share_id = None
    await session.commit()
    return {"ok": True}


@router.get("/share/{share_id}")
async def shared(share_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    conv = await session.scalar(select(Conversation).where(Conversation.share_id == share_id))
    if conv is None:
        raise ApiError(404, "not_found", "This shared conversation doesn't exist or was unshared.")
    msgs = (await session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    )).scalars().all()
    return {"conversation": {"title": conv.title, "created_at": _iso(conv.created_at)},
            "messages": [message_public(m, public=True) for m in msgs]}


@router.get("/conversations/{conversation_id}/messages/{message_id}/site.zip")
async def download_site(conversation_id: str, message_id: str, user: User = Depends(require_user),
                        session: AsyncSession = Depends(get_session)) -> Response:
    conv = await _owned(session, conversation_id, user)
    msg = await session.get(Message, message_id)
    if msg is None or msg.conversation_id != conv.id:
        raise ApiError(404, "not_found", "Message not found.")
    html = site.extract_html(msg.content)
    if not html:
        raise ApiError(404, "not_found", "This message doesn't contain a website.")
    title = site.site_title(html, conv.title)
    return Response(site.zip_site(html, title), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{site.slugify(title)}.zip"'})


@router.get("/conversations/{conversation_id}/export.md")
async def export_markdown(conversation_id: str, user: User = Depends(require_user),
                          session: AsyncSession = Depends(get_session)) -> Response:
    conv = await _owned(session, conversation_id, user)
    msgs = (await session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    )).scalars().all()
    lines = [f"# {conv.title}", ""]
    for m in msgs:
        who = "You" if m.role == "user" else ((m.meta or {}).get("model") or {}).get("name", settings.brand_name)
        lines += [f"## {who}", "", m.content, ""]
    return Response("\n".join(lines), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{site.slugify(conv.title)}.md"'})
