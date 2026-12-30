"""Plugins a user can switch on or off (stored in User.prefs["plugins"]). The plugins themselves
run inside the engine before the models answer: see app/engine/plugins.py."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from .. import web
from ..db import get_session
from ..deps import require_member, require_user
from ..engine import plugins
from ..errors import ApiError
from ..models import User

router = APIRouter(prefix="/plugins", tags=["plugins"])


class ToggleIn(BaseModel):
    enabled: bool


def _view(user: User) -> dict[str, Any]:
    provider = web.search_provider()
    return {
        "plugins": plugins.public_list(user.prefs, is_admin=user.is_admin),
        "editable": not user.is_guest,
        "search_provider": web.SEARCH_NAMES.get(provider[0]) if provider else None,
    }


@router.get("")
async def list_plugins(user: User = Depends(require_user)) -> dict[str, Any]:
    return _view(user)


@router.put("/{plugin_id}")
async def toggle(plugin_id: str, body: ToggleIn, user: User = Depends(require_member),
                 session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    plugin = plugins.BY_ID.get(plugin_id)
    if plugin is None:
        raise ApiError(404, "not_found", "Unknown plugin.")
    if plugin.coming_soon and body.enabled:
        raise ApiError(400, "coming_soon", f"{plugin.name} isn't available yet.")
    prefs = dict(user.prefs or {})  # a new dict, so SQLAlchemy sees the JSON change
    chosen = dict(prefs.get("plugins") or {})
    chosen[plugin_id] = body.enabled
    prefs["plugins"] = chosen
    user.prefs = prefs
    await session.commit()
    return _view(user)
