"""File uploads: images, documents, data files and whole folders (processing in app/uploads.py).

Uploads need a confirmed account. Each file is checked by its content and limited by plan, then
stored in the user's own folder; only its owner can read it back. Chat requests refer to
uploads by id (POST /chat with file_ids).
"""
from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from .. import filestore, uploads
from ..db import get_session
from ..deps import client_ip, require_app_user, require_member
from ..errors import ApiError
from ..models import Upload, User, uid, utcnow
from ..plans import plan_for
from ..ratelimit import enforce
from .common import require_confirmed_email

router = APIRouter(prefix="/files", tags=["files"])

FILE_ID = re.compile(r"^[0-9a-f]{32}$")
PROCESS_TIMEOUT_S = 90
FORM_OVERHEAD = uploads.MB  # multipart headers and boundaries
APP_PICTURE_HOURS = 1  # what the Lumisk app saw (screen or camera): kept only for follow-up questions


def file_public(row: Upload, text_chars: int | None = None) -> dict[str, Any]:
    return {
        "id": row.id, "name": row.name, "kind": row.kind, "mime": row.mime, "size": row.size,
        "text_chars": text_chars if text_chars is not None else len(row.text or ""),
        "meta": row.meta or {}, "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def _limits(user: User) -> dict[str, int]:
    return uploads.limits(plan_for(user.plan_id, user.is_guest).id)


async def _guard(request: Request, user: User) -> dict[str, int]:
    require_confirmed_email(user)
    if user.abuse_flag:
        raise ApiError(403, "account_restricted", "This account is restricted. Please contact support.")
    await enforce(f"upload:{user.id}", 120, 3_600, "You've uploaded a lot in the last hour. Please wait a little.")
    await enforce(f"upload-ip:{client_ip(request)}", 300, 3_600, "Too many uploads from this network. Please wait a little.")
    return _limits(user)


def _check_length(request: Request, limit: int) -> None:
    """Refuse oversized bodies before parsing them (uvicorn enforces the declared length)."""
    raw = request.headers.get("content-length", "")
    if not raw.isdigit():
        raise ApiError(411, "length_required", "The upload size was missing. Please try again.")
    if int(raw) > limit + FORM_OVERHEAD:
        raise ApiError(413, "file_too_large", f"That's too large for your plan (max {limit // uploads.MB} MB).")


async def used_bytes(session: AsyncSession, user_id: str) -> int:
    total = await session.scalar(select(func.coalesce(func.sum(Upload.size), 0)).where(Upload.user_id == user_id))
    return int(total or 0)


async def _run(fn: Any, *args: Any) -> Any:
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *args), PROCESS_TIMEOUT_S)
    except uploads.UploadError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from None
    except asyncio.TimeoutError:
        raise ApiError(422, "too_slow", "That file took too long to read. Try a smaller file.") from None


async def _save(session: AsyncSession, user: User, name: str, processed: uploads.Processed, quota: int) -> Upload:
    if await used_bytes(session, user.id) + len(processed.data) > quota:
        raise ApiError(413, "storage_full", f"Your file storage is full ({quota // uploads.MB} MB). "
                                            "Delete files you don't need in Settings → Files.")
    upload_id = uid()
    await filestore.save(user.id, f"{upload_id}{processed.ext}", processed.data)
    row = Upload(id=upload_id, user_id=user.id, name=name, kind=processed.kind, mime=processed.mime,
                 ext=processed.ext, size=len(processed.data), sha256=uploads.sha256(processed.data),
                 text=processed.text, meta=processed.meta or None)
    session.add(row)
    try:
        await session.commit()
    except Exception:
        await filestore.delete(user.id, f"{upload_id}{processed.ext}")
        raise
    return row


async def delete_app_pictures(session: AsyncSession, user_id: str | None = None) -> int:
    """Pictures of the screen or from the camera aren't files the user chose to keep, so they go after an hour."""
    query = select(Upload).where(Upload.kind == "image", Upload.meta["app"].as_boolean().is_(True),
                                 Upload.created_at < utcnow() - timedelta(hours=APP_PICTURE_HOURS))
    rows = (await session.execute(query.where(Upload.user_id == user_id) if user_id else query)).scalars().all()
    gone = [(r.user_id, f"{r.id}{r.ext}") for r in rows]
    for row in rows:
        await session.delete(row)
    await session.commit()
    for item in gone:
        await filestore.delete(*item)
    return len(gone)


@router.post("")
async def upload_file(request: Request, user: User = Depends(require_app_user),
                      session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One file: an image, PDF, Word, Excel, PowerPoint, CSV/TSV/JSON, or a text or code file.
    The Lumisk app may send pictures only (what it was asked to look at)."""
    if user.is_guest:
        raise ApiError(403, "signup_required", "Create a free account to use this.")
    by_app = bool(getattr(request.state, "by_device", False))
    limit = await _guard(request, user)
    _check_length(request, limit["file_bytes"])
    async with request.form(max_files=1, max_fields=2) as form:
        item = form.get("file")
        if not isinstance(item, UploadFile):
            raise ApiError(400, "no_file", "Choose a file to upload.")
        data = await item.read(limit["file_bytes"] + 1)
        name = uploads.clean_name(item.filename or "file")
    if len(data) > limit["file_bytes"]:
        raise ApiError(413, "file_too_large", f"That file is too large for your plan (max {limit['file_bytes'] // uploads.MB} MB).")
    processed: uploads.Processed = await _run(uploads.process, data, name)
    if by_app:
        if processed.kind != "image":
            raise ApiError(415, "pictures_only", "The Lumisk app can only send pictures.")
        processed.meta["app"] = True
    row = await _save(session, user, name, processed, limit["storage_bytes"])
    return {"file": file_public(row)}


@router.post("/folder")
async def upload_folder(request: Request, user: User = Depends(require_member),
                        session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """A whole folder, sent as `files` parts with matching `paths` (each file's path inside the folder)."""
    limit = await _guard(request, user)
    _check_length(request, limit["folder_bytes"])
    entries: list[tuple[str, bytes]] = []
    total = too_big = 0
    async with request.form(max_files=uploads.FOLDER_MAX_FILES + 1, max_fields=uploads.FOLDER_MAX_FILES + 8) as form:
        files = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
        paths = [p for p in form.getlist("paths") if isinstance(p, str)]
        if not files:
            raise ApiError(400, "no_file", "Choose a folder to upload.")
        if len(files) > uploads.FOLDER_MAX_FILES:
            raise ApiError(413, "too_many_files", f"Folders can have up to {uploads.FOLDER_MAX_FILES} files. Pick a smaller folder.")
        for index, item in enumerate(files):
            rel = uploads.clean_rel_path(paths[index] if index < len(paths) else (item.filename or ""))
            if rel is None or uploads.skipped_dir(rel):
                continue
            data = await item.read(limit["file_bytes"] + 1)
            if len(data) > limit["file_bytes"]:
                too_big += 1
                continue
            total += len(data)
            if total > limit["folder_bytes"]:
                raise ApiError(413, "folder_too_large", f"That folder is too large for your plan (max {limit['folder_bytes'] // uploads.MB} MB).")
            entries.append((rel, data))
    if not entries:
        raise ApiError(400, "empty_folder", "There's nothing we can read in that folder.")
    first = entries[0][0]
    folder = uploads.clean_name(first.split("/")[0] if "/" in first else "folder", "folder")
    text, meta = await _run(uploads.bundle_folder, entries, folder)
    if too_big:
        meta["too_large"] = too_big
    processed = uploads.Processed("folder", "text/plain", ".txt", text.encode("utf-8"), text, meta)
    row = await _save(session, user, folder, processed, limit["storage_bytes"])
    return {"file": file_public(row)}


@router.get("")
async def list_files(user: User = Depends(require_member), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.execute(
        select(Upload, func.length(Upload.text)).where(Upload.user_id == user.id)
        .order_by(Upload.created_at.desc()).limit(200)
    )).all()
    limit = _limits(user)
    return {
        "files": [file_public(row, int(chars or 0)) for row, chars in rows],
        "used_bytes": await used_bytes(session, user.id),
        "storage_bytes": limit["storage_bytes"],
        "limits": limit,
    }


async def _owned(session: AsyncSession, user: User, file_id: str) -> Upload:
    row = await session.get(Upload, file_id) if FILE_ID.match(file_id) else None
    if row is None or row.user_id != user.id:
        raise ApiError(404, "not_found", "File not found.")
    return row


@router.get("/{file_id}/content")
async def file_content(file_id: str, download: bool = False, user: User = Depends(require_member),
                       session: AsyncSession = Depends(get_session)) -> Response:
    """The stored bytes. Images show inline; everything else downloads, never renders."""
    row = await _owned(session, user, file_id)
    try:
        data = await filestore.load(row.user_id, f"{row.id}{row.ext}")
    except OSError:
        raise ApiError(404, "not_found", "That file is no longer stored.") from None
    inline = row.mime in uploads.IMAGE_MIMES and not download
    stem = PurePosixPath(row.name).stem[:150] or "file"
    filename = quote(f"{stem}{row.ext}")
    return Response(data, media_type=row.mime if inline else "application/octet-stream", headers={
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{filename}",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, max-age=3600",
    })


@router.delete("/{file_id}")
async def delete_file(file_id: str, user: User = Depends(require_member),
                      session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    row = await _owned(session, user, file_id)
    ext = row.ext
    await session.delete(row)
    await session.commit()
    await filestore.delete(user.id, f"{file_id}{ext}")
    return {"ok": True}
