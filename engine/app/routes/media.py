"""Generated media (images), for the person who made them and for chats they shared. File names are random UUIDs; SVGs are served with a CSP that blocks scripts."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from .. import filestore
from ..config import MEDIA_DIR, settings
from ..db import get_session
from ..deps import user_or_device
from ..errors import ApiError
from ..models import User

router = APIRouter(tags=["media"])

_NAME = re.compile(r"^[a-f0-9]{32}\.(png|jpg|webp|svg|mp4)$")
_MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml", "mp4": "video/mp4"}


@router.get("/media/{name}")
async def media(name: str, user: User | None = Depends(user_or_device), session: AsyncSession = Depends(get_session)) -> Response:
    match = _NAME.match(name)
    path = MEDIA_DIR / name
    if not match or not (settings.hosted or path.is_file()):
        raise ApiError(404, "not_found", "File not found.")
    owner = await filestore.owner_of(session, name)
    if owner is None or not ((user is not None and user.id == owner) or await filestore.is_shared(session, name, owner)):
        raise ApiError(404, "not_found", "File not found.")
    mime = _MIME[match.group(1)]
    headers = {
        # Only the person's own browser keeps the picture, and not for long: a chat can stop being shared.
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
    }
    if not settings.hosted:
        return FileResponse(path, media_type=mime, headers=headers)
    try:
        data = await filestore.load(filestore.MEDIA, name)
    except FileNotFoundError:
        raise ApiError(404, "not_found", "File not found.") from None
    pieces = (data[i:i + 262_144] for i in range(0, len(data), 262_144))  # in pieces: Vercel caps whole answers at 4.5 MB
    return StreamingResponse(pieces, media_type=mime, headers=headers)
