"""Agent mode: sandbox status and the Files panel (list, read, download), all scoped to the user's own
conversations. Nothing here runs a command; the agent loop does that inside the sandbox."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..agent.sandbox import FILE_READ_MAX, SandboxError, relative, resolve, sandboxes
from ..db import get_session
from ..deps import require_user
from ..errors import ApiError
from ..models import Conversation, User

router = APIRouter(prefix="/agent", tags=["agent"])


@router.get("/status")
async def status(user: User = Depends(require_user)) -> dict[str, Any]:
    kind, why = sandboxes.mode()
    hint = None
    if kind == "demo":
        hint = "Demo sandbox: files work, programs don't. Add E2B_API_KEY to .env for a real Linux sandbox."
    elif kind == "off":
        hint = why
    return {"available": kind != "off" and not user.is_guest, "sandbox": kind, "hint": hint,
            "guest": user.is_guest}


async def _own_conversation(session: AsyncSession, user: User, conversation_id: str) -> Conversation:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise ApiError(404, "not_found", "Conversation not found.")
    return conversation


@router.get("/{conversation_id}/files")
async def list_files(conversation_id: str, user: User = Depends(require_user),
                     session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _own_conversation(session, user, conversation_id)
    box = sandboxes.peek(conversation_id)
    if box is None:
        return {"live": False, "entries": []}  # asleep: the panel shows the last saved list
    try:
        return {"live": True, "sandbox": box.kind, "entries": [e.public() for e in await box.list()]}
    except SandboxError as exc:
        raise ApiError(503, "sandbox_unavailable", str(exc)) from None


@router.get("/{conversation_id}/file")
async def read_file(conversation_id: str, path: str = Query(..., max_length=500), download: bool = False,
                    user: User = Depends(require_user), session: AsyncSession = Depends(get_session)) -> Response:
    await _own_conversation(session, user, conversation_id)
    box = sandboxes.peek(conversation_id)
    if box is None:
        raise ApiError(409, "sandbox_asleep", "The sandbox is asleep. Send a message in Agent mode to wake it.")
    try:
        full = resolve(path)
        text = await box.read(full)
    except ValueError as exc:
        raise ApiError(404, "not_found", str(exc)) from None
    except SandboxError as exc:
        raise ApiError(503, "sandbox_unavailable", str(exc)) from None
    name = relative(full).rsplit("/", 1)[-1] or "file.txt"
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if download:
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)[:120] or "file.txt"
        headers["Content-Disposition"] = f'attachment; filename="{safe}"'
    # Always plain text: a file the agent wrote never runs as a page on this site.
    return Response(text[:FILE_READ_MAX], media_type="text/plain; charset=utf-8", headers=headers)


@router.post("/{conversation_id}/stop")
async def stop(conversation_id: str, user: User = Depends(require_user),
               session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    await _own_conversation(session, user, conversation_id)
    await sandboxes.close(conversation_id)
    return {"ok": True}
