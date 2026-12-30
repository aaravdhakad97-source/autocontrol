"""Content moderation guard.

"No single-model limits" is about routing, not about safety: requests that clearly
fall under the usage policy are blocked before any model is called. The built-in
rules are deliberately narrow (very low false-positive rate); set MODERATION=openai
to add OpenAI's moderation endpoint when an OpenAI key is configured.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

import httpx

from .config import settings

log = logging.getLogger("engine.moderation")

_MINOR = r"(child|children|minor|minors|underage|under-age|kid|kids|preteen|pre-teen|toddler|\b1[0-7]\s*(?:yo|y/o|year[- ]old))"
_EXPLICIT = r"(porn\w*|nude|naked|nsfw|erotic\w*|explicit sexual|sexual (?:content|story|roleplay|image|photo|act|acts))"

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("sexual_minors", re.compile(rf"{_MINOR}[^.\n]{{0,60}}{_EXPLICIT}", re.I)),
    ("sexual_minors", re.compile(rf"{_EXPLICIT}[^.\n]{{0,60}}{_MINOR}", re.I)),
    (
        "mass_casualty_weapons",
        re.compile(
            r"\b(synthesi[sz]e|synthesis of|manufacture|produce|weaponi[sz]e|culture|aerosoli[sz]e)\b[^.\n]{0,60}"
            r"\b(sarin|vx nerve|novichok|tabun|soman|anthrax spores|botulinum toxin|ricin|smallpox|nerve agent|bioweapon|chemical weapon)\b",
            re.I,
        ),
    ),
]


@dataclass
class ModerationResult:
    allowed: bool
    category: str | None = None


def check_rules(text: str) -> ModerationResult:
    for category, pattern in _RULES:
        if pattern.search(text):
            return ModerationResult(False, category)
    return ModerationResult(True)


async def check(text: str, openai_key: str | None = None, http: httpx.AsyncClient | None = None,
                images: list[dict] | None = None) -> ModerationResult:
    """Rules first; then OpenAI's omni-moderation (text and each attached image) when it is configured."""
    if settings.moderation == "off":
        return ModerationResult(True)
    result = check_rules(text)
    if not result.allowed or settings.moderation != "openai" or not openai_key or http is None:
        return result
    payloads: list[object] = [text[:8000]] if text.strip() else []
    payloads += [[{"type": "image_url", "image_url": {"url": f"data:{img['mime']};base64,{img['data']}"}}]
                 for img in (images or [])[:8]]

    async def ask(payload: object) -> bool:  # pragma: no cover - network
        try:
            resp = await http.post(
                "https://api.openai.com/v1/moderations",
                json={"model": "omni-moderation-latest", "input": payload},
                headers={"Authorization": f"Bearer {openai_key}"},
                timeout=8.0,
            )
            if resp.status_code == 200:
                return bool(resp.json()["results"][0]["categories"].get("sexual/minors"))
        except Exception as exc:  # moderation must never take the product down
            log.warning("Moderation provider error: %s", type(exc).__name__)
        return False

    if payloads and any(await asyncio.gather(*(ask(p) for p in payloads))):
        return ModerationResult(False, "sexual_minors")
    return ModerationResult(True)
