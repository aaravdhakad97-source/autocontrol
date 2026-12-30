"""Where uploaded files and generated pictures are kept.

On a computer they are plain files in the data folder. A hosted Lumisk (Vercel) has no disk that lasts,
so there they live in the database, next to the row that describes them.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from sqlalchemy import delete as sql_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import DATA_DIR, MEDIA_DIR, settings
from .db import SessionLocal
from .models import Conversation, MediaFile, Message, StoredFile

MEDIA = "media"


def _path(folder: str, name: str) -> Path:
    return MEDIA_DIR / name if folder == MEDIA else DATA_DIR / "uploads" / folder / name


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


async def save(folder: str, name: str, data: bytes, owner: str | None = None) -> None:
    """`folder` is the owner's user id, or MEDIA for generated pictures (then `owner` is whose it is)."""
    if owner is not None:
        async with SessionLocal() as session:
            await session.merge(MediaFile(name=name, user_id=owner))
            await session.commit()
    if not settings.hosted:
        await asyncio.to_thread(_write, _path(folder, name), data)
        return
    async with SessionLocal() as session:
        await session.merge(StoredFile(id=f"{folder}/{name}", user_id=None if folder == MEDIA else folder, data=data))
        await session.commit()


async def load(folder: str, name: str) -> bytes:
    """Raises FileNotFoundError when it isn't there."""
    if not settings.hosted:
        return await asyncio.to_thread(_path(folder, name).read_bytes)
    async with SessionLocal() as session:
        data = await session.scalar(select(StoredFile.data).where(StoredFile.id == f"{folder}/{name}"))
    if data is None:
        raise FileNotFoundError(name)
    return bytes(data)


async def delete(folder: str, name: str) -> None:
    if not settings.hosted:
        await asyncio.to_thread(_path(folder, name).unlink, missing_ok=True)
        return
    async with SessionLocal() as session:
        await session.execute(sql_delete(StoredFile).where(StoredFile.id == f"{folder}/{name}"))
        await session.commit()


# ------------------------------------------------------------------ whose picture it is
def _names(images: object) -> set[str]:
    """The pictures an answer made, from what the engine saved with it (never from its words: anyone can paste a link)."""
    rows = images if isinstance(images, list) else []
    return {str(i.get("url") or "").rpartition("/")[2] for i in rows if isinstance(i, dict)} - {""}


async def owner_of(session: AsyncSession, name: str) -> str | None:
    """The user id. Pictures made before owners were saved belong to whoever has the answer that made them."""
    row = await session.get(MediaFile, name)
    if row is not None:
        return row.user_id
    found = await session.execute(
        select(Conversation.user_id, Message.meta).join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.role == "assistant", Message.content.contains(name)).order_by(Message.created_at))
    return next((user_id for user_id, meta in found if name in _names((meta or {}).get("images"))), None)


async def is_shared(session: AsyncSession, name: str, owner: str) -> bool:
    """Is it in a chat its owner shared with a link?"""
    return bool(await session.scalar(
        select(Message.id).join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == owner, Conversation.share_id.is_not(None), Message.content.contains(name)).limit(1)))


async def pictures_of(session: AsyncSession, user_id: str) -> list[str]:
    """Every generated picture of one person, for deleting their account."""
    mine = set((await session.scalars(select(MediaFile.name).where(MediaFile.user_id == user_id))).all())
    metas = await session.scalars(select(Message.meta).join(Conversation, Conversation.id == Message.conversation_id).where(
        Conversation.user_id == user_id, Message.role == "assistant", Message.content.contains("/media/")))
    for meta in metas.all():
        for name in _names((meta or {}).get("images")) - mine:
            if await owner_of(session, name) == user_id:
                mine.add(name)
    return sorted(mine)
