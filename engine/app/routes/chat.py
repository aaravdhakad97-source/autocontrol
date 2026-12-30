"""POST /chat: the Guard step, then a Server-Sent Events stream from the pipeline.

Guard = session (auto guest), abuse flag, rate limits, input limits, moderation,
concurrency cap, classification + strategy, credit reservation (or a guest try).
Everything that can fail with a clear status code fails here, before streaming.
"""
from __future__ import annotations

import asyncio
import base64
import re
import uuid
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import apps as app_lib
from .. import filestore, credits, moderation, routines, settings_store, uploads
from ..agent.sandbox import sandboxes
from ..config import settings
from ..db import get_session
from ..deps import client_ip, require_app_user, require_user, user_or_device
from ..errors import ApiError
from ..models import AppConnection, Conversation, Message, Project, Task, Upload, User, uid
from ..plans import RESERVE, Plan, credits_for, plan_for
from ..providers.base import GenerateRequest
from ..providers.registry import registry
from ..ratelimit import enforce
from ..spend import guard as spend_guard
from ..engine import pipeline, plugins as plugin_set, research, router as model_router, site
from .. import connect_here
from ..devices_hub import hub as device_hub
from ..engine.classifier import (
    MODE_INTENT, about_picture, answers_questions, classify, is_site_edit, needs_details, parse_slash, wants_action, wants_app, wants_chat_app,
    wants_computer,
)
from ..engine.context import ChatContext, UsageRecord
from ..engine.events import Emitter, sse
from ..engine.executor import AllModelsFailed, Executor
from ..engine.prompts import attachments_block, project_knowledge_block, system_prompt
from ..engine.strategies import media_follow_up
from .projects import CONTEXT_CHARS as PROJECT_CONTEXT_CHARS
from .projects import project_context
from .common import create_guest, open_session, require_confirmed_email, set_session_cookie, tiers_for

router = APIRouter(tags=["chat"])

MODES = {"auto", "chat", "website", "code", "debug", "image", "research", "document", "translation", "compare", "team",
         "agent"}


class Attachment(BaseModel):
    name: str = Field(max_length=200)
    content: str = Field(max_length=400_000)
    size: int | None = None


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=120_000)
    conversation_id: str | None = Field(default=None, max_length=32)
    mode: str = "auto"
    team: bool = False
    model: str | None = Field(default=None, max_length=200)
    attachments: list[Attachment] = Field(default_factory=list, max_length=8)
    file_ids: list[str] = Field(default_factory=list, max_length=10)  # uploads (POST /files)
    regenerate: bool = False
    edit: bool = False  # with regenerate: replace the last message with this text, then answer again
    temporary: bool = False  # a new chat that stays out of the history and is deleted within a day
    tz: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_+\-/]+$")  # browser time zone
    voice: bool = False  # sent from voice chat: answer in a short, spoken style
    hands_free: bool = False  # spoken to the Lumisk app: anyone in the room could be talking, so the risky things ask
    trust_voice: bool = False  # ...unless its owner turned that off in the app
    project_id: str | None = Field(default=None, max_length=32)  # start the new chat inside this project
    style: str | None = Field(default=None, pattern=r"^(normal|concise|explanatory|formal)$")
    repo_ids: list[str] = Field(default_factory=list, max_length=3)  # connected GitHub repos to read for this message
    # The Lumisk app opened these while the sentence was still being said ("open Claude and..."): don't open them again.
    opened: list[str] = Field(default_factory=list, max_length=3)


FILE_ID = re.compile(r"^[0-9a-f]{32}$")
CARRY_IMAGES_LOOKBACK = 6  # messages: a follow-up question still sees the image it is about


async def _load_uploads(session: AsyncSession, user: User, ids: list[str], *, missing_ok: bool = False) -> list[Upload]:
    """The user's own uploads, in the order given. Someone else's id reads as missing."""
    wanted = list(dict.fromkeys(i for i in ids if FILE_ID.match(i)))
    if len(wanted) != len(ids) and not missing_ok:
        raise ApiError(400, "invalid_request", "One of the attached files isn't valid. Remove it and try again.")
    if not wanted:
        return []
    rows = (await session.execute(select(Upload).where(Upload.id.in_(wanted), Upload.user_id == user.id))).scalars().all()
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(wanted) and not missing_ok:
        raise ApiError(404, "file_not_found", "One of the attached files was deleted. Remove it and try again.")
    return [by_id[i] for i in wanted if i in by_id]


async def _image_payloads(user: User, rows: list[Upload], *, missing_ok: bool = False) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    for row in rows:
        try:
            data = await filestore.load(user.id, f"{row.id}{row.ext}")
        except OSError:
            if missing_ok:
                continue
            raise ApiError(404, "file_not_found", f"{row.name} is no longer stored. Remove it and try again.") from None
        meta = row.meta or {}
        images.append({"file_id": row.id, "name": row.name, "mime": row.mime, "width": meta.get("width"),
                       "height": meta.get("height"), "data": base64.b64encode(data).decode("ascii")})
    return images


def _file_attachments(rows: list[Upload], budget: int, notes: list[str]) -> list[dict[str, Any]]:
    """Extracted text of uploaded documents, cut to what the plan allows (with a visible note)."""
    out: list[dict[str, Any]] = []
    for row in rows:
        text = row.text or ""
        allowed = max(0, budget)
        if len(text) > allowed:
            cut = len(text) - allowed
            text = text[:allowed] + f"\n\n[… {cut:,} more characters of this file weren't included: your plan's limit was reached]"
            notes.append(f"Part of {row.name} was left out to fit your plan's limit.")
        budget -= min(len(row.text or ""), allowed)
        out.append({"name": row.name, "content": text, "size": row.size, "file_id": row.id, "kind": row.kind})
    return out


def _image_refs(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"file_id": i["file_id"], "name": i["name"], "width": i.get("width"), "height": i.get("height")} for i in images]


class EnhanceIn(BaseModel):
    message: str = Field(min_length=1, max_length=8_000)


def _limits(user: User, plan: Plan) -> tuple[int, int, int]:
    """(max message chars, max attachment chars, max concurrent jobs)"""
    if user.is_guest:
        return 8_000, 60_000, 1
    if plan.id == "free":
        return 32_000, 200_000, 2
    return 120_000, 800_000, 4 if plan.priority <= 1 else 6


def requests_per_minute(user: User, plan: Plan) -> int:
    """Paid plans get higher limits: Free and Mini 20, Starter and Pro 40, Ultra/Team 60 requests a minute."""
    return 6 if user.is_guest else 20 * (1 + plan.priority)


def make_title(text: str, attachments: list[dict[str, Any]]) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean and attachments:
        return f"About {attachments[0]['name']}"[:60]
    if len(clean) > 56:
        clean = clean[:56].rsplit(" ", 1)[0] + "…"
    return (clean[:1].upper() + clean[1:]) or "New chat"


_HTML_BLOCK = re.compile(r"```html[\s\S]*?(?:```|$)", re.I)


async def build_history(session: AsyncSession, conversation_id: str, plan: Plan, is_guest: bool,
                        before: Message | None = None, user_id: str | None = None,
                        file_budget: int = 0) -> tuple[list[dict[str, Any]], str | None]:
    """Recent turns within a character budget, newest kept first. Also returns the last generated site.

    Files uploaded in earlier turns stay in context (so "what does section 3 say?" works) within
    `file_budget` characters, newest first; older or larger ones are named but not repeated.
    """
    query = select(Message).where(Message.conversation_id == conversation_id)
    if before is not None:
        query = query.where(Message.created_at < before.created_at)
    rows = list((await session.execute(query.order_by(Message.created_at.desc()).limit(40))).scalars().all())
    rows.reverse()

    previous_html = None
    for msg in reversed(rows):
        if msg.role == "assistant" and ((msg.meta or {}).get("artifact") or {}).get("type") == "website":
            previous_html = site.extract_html(msg.content)
            break

    upload_ids = [str(f.get("file_id")) for msg in rows if msg.role == "user"
                  for f in ((msg.meta or {}).get("files") or []) if f.get("file_id")]
    texts: dict[str, str] = {}
    if upload_ids and user_id and file_budget > 0:
        found = await session.execute(select(Upload.id, Upload.text).where(Upload.id.in_(upload_ids), Upload.user_id == user_id))
        texts = {row_id: text or "" for row_id, text in found.all()}

    budget = 12_000 if is_guest else (24_000 if plan.id == "free" else 120_000)
    turns: list[dict[str, Any]] = []
    used = 0
    files_used = 0
    for msg in reversed(rows):  # newest first, so the budget keeps the most recent context
        if msg.role not in ("user", "assistant"):
            continue
        content = msg.content or ""
        file_chars = 0  # uploaded file text counts against file_budget, not the turn budget
        if msg.role == "assistant":
            content = _HTML_BLOCK.sub("[website code omitted]", content)
        else:
            meta = msg.meta or {}
            files = meta.get("attachments") or []
            blocks = [attachments_block([f]) for f in files if f.get("content")]
            if blocks and used + len(content) + sum(map(len, blocks)) < budget:
                content = "\n\n".join(blocks) + "\n\n" + content
            elif files:
                content = f"[attached: {', '.join(f.get('name', 'file') for f in files)}]\n\n{content}"
            uploaded: list[str] = []
            skipped: list[str] = []
            for ref in meta.get("files") or []:
                body = texts.get(str(ref.get("file_id")))
                if body is not None and files_used + len(body) <= file_budget:
                    files_used += len(body)
                    uploaded.append(attachments_block([{"name": ref.get("name", "file"), "content": body}]))
                else:
                    skipped.append(str(ref.get("name", "file")))
            if skipped:
                content = f"[attached earlier, not repeated here: {', '.join(skipped)}]\n\n{content}"
            if uploaded:
                file_chars = sum(len(b) + 2 for b in uploaded)
                content = "\n\n".join(uploaded) + "\n\n" + content
            if meta.get("image_files"):
                count = len(meta["image_files"])
                content = f"[{count} image{'s' if count > 1 else ''} attached]\n\n{content}"
        if used + len(content) - file_chars > budget:
            break
        used += len(content) - file_chars
        turns.append({"role": msg.role, "content": content})
    turns.reverse()

    merged: list[dict[str, Any]] = []
    for turn in turns:  # providers want alternating roles, starting with the user
        if merged and merged[-1]["role"] == turn["role"]:
            merged[-1] = {"role": turn["role"], "content": merged[-1]["content"] + "\n\n" + turn["content"]}
        else:
            merged.append(turn)
    while merged and merged[0]["role"] != "user":
        merged.pop(0)
    if merged and merged[-1]["role"] == "user":
        merged.pop()  # an unanswered user turn (failed earlier) would break alternation
    return merged, previous_html


def choose_strategy(intent: str, mode: str, team: bool, plan: Plan, is_guest: bool, text: str,
                    previous_html: str | None) -> str:
    if mode == "agent":
        return "agent"
    if mode == "compare":
        return "compare"
    if intent == "image":
        return "image"
    if intent == "video":
        return "video"  # Lumisk makes it itself: a storyboard, painted scenes, its own renderer
    if intent == "audio":
        raise ApiError(400, "needs_app", "To make audio, connect an app that does it (fal or ElevenLabs, "
                                         "for example) in Plugins, Apps. Then ask again.")
    if previous_html and is_site_edit(text, True) and (intent in ("website_build", "chat", "document", "code") or mode == "website"):
        return "website_edit"
    if intent == "website_build":
        return "pipeline"
    if team and plan.team_mode and not is_guest:
        return "fusion"
    return "single"


NO_AUTO_TEAM_INTENTS = {"website_build", "image", "video", "audio", "translation"}
AUTO_TEAM_MODES = {"auto", "chat", "code", "debug", "research", "document"}


def auto_team_on(user: User) -> bool:
    """The user's own switch (Settings → Preferences); on unless they turned it off."""
    return bool((user.prefs or {}).get("auto_team", True))


def auto_team_plan(plan: Plan, user: User) -> bool:
    return not user.is_guest and plan.team_mode and (plan.price_month > 0 or user.is_admin)


def wants_auto_team(intent: str, difficulty: str, mode: str, plan: Plan, user: User, pinned: str | None,
                    voice: bool) -> bool:
    """Hard questions get several models working together (Team mode) without the user asking.

    Paid plans only (a team answer costs more credits; free accounts can still switch Team on).
    Never for a model the user picked, voice chat (speed first), or tasks where merged drafts
    don't help (sites, media, translation)."""
    setting = settings.auto_team
    if setting not in ("hard", "always") or not auto_team_plan(plan, user) or pinned or voice:
        return False
    if mode not in AUTO_TEAM_MODES or intent in NO_AUTO_TEAM_INTENTS or not auto_team_on(user):
        return False
    return difficulty == "hard" or (setting == "always" and difficulty != "easy")


def spoken_weights(weights: dict[str, float]) -> dict[str, float]:
    """Spoken to: an answer in two seconds beats a slightly better one in twenty, so speed counts twice as much."""
    w = dict(weights)
    w["speed"] = w.get("speed", 0.2) * 2.2
    total = sum(w.values()) or 1.0
    return {k: round(v / total, 4) for k, v in w.items()}


async def _stream(em: Emitter, request: Request) -> AsyncIterator[str]:
    yield ": stream open\n\n"
    while True:
        try:
            item = await asyncio.wait_for(em.queue.get(), timeout=15)
        except asyncio.TimeoutError:
            yield ": keep-alive\n\n"
            continue
        if item is None:
            break
        event, data = item
        yield sse(event, data)


@router.post("/chat")
async def chat(body: ChatIn, request: Request, session: AsyncSession = Depends(get_session)) -> StreamingResponse:
    await registry.maybe_reload_env()  # a key pasted into .env a second ago is usable right away
    await spend_guard.refresh()  # cached; pauses paid models once the engine-wide budget is spent
    user = await user_or_device(request, session)
    new_token: str | None = None
    if user is None:
        user = await create_guest(session, request)
        new_token = await open_session(session, user, request)
    if user.abuse_flag:
        raise ApiError(403, "account_restricted", "This account is restricted. Please contact support.")
    require_confirmed_email(user)
    plan = plan_for(user.plan_id, user.is_guest)
    ip = client_ip(request)
    await enforce(f"chat:user:{user.id}", requests_per_minute(user, plan), 60)
    await enforce(f"chat:ip:{ip}", 60, 60)
    max_chars, max_files, max_jobs = _limits(user, plan)
    if await pipeline.running_everywhere(session, user.id) >= max_jobs:
        raise ApiError(429, "too_many_jobs", "You already have a request running. Wait for it to finish or stop it.")

    if not user.is_guest:
        await device_hub.sync(user.id)
    mode = body.mode if body.mode in MODES else "auto"
    slash, text = parse_slash(body.message)
    if slash:
        mode = slash
    team = body.team
    if mode == "team":
        team, mode = True, "auto"
    if mode in ("terminal", "agent"):
        mode = "agent"
        if user.is_guest:
            raise ApiError(403, "signup_required", "Create a free account to use Agent mode (terminal, files and browser).")
        kind, why = sandboxes.mode()
        if kind == "off" and not user.is_admin and not device_hub.online(user.id) and not getattr(request.state, "scheduled", False):
            raise ApiError(400, "agent_off", why or "Agent mode isn't available on this server yet.")
    text = text.strip()
    attachments = [a.model_dump() for a in body.attachments]  # text files read in the browser (guests)
    file_ids = list(body.file_ids)
    if file_ids and user.is_guest:
        raise ApiError(403, "signup_required", "Create a free account to attach files and images.")

    # Conversation (must belong to this user).
    conversation: Conversation | None = None
    if body.conversation_id:
        conversation = await session.get(Conversation, body.conversation_id)
        if conversation is None or conversation.user_id != user.id:
            raise ApiError(404, "not_found", "Conversation not found.")
    start_in: str | None = None  # a new chat started from a project's page
    if conversation is None and body.project_id and not user.is_guest:
        project_row = await session.get(Project, body.project_id)
        if project_row is None or project_row.user_id != user.id:
            raise ApiError(404, "not_found", "Project not found.")
        start_in = project_row.id

    user_message: Message | None = None
    carried_ids: list[str] | None = None
    if body.regenerate:
        if conversation is None:
            raise ApiError(400, "invalid_request", "Nothing to regenerate.")
        user_message = await session.scalar(
            select(Message).where(Message.conversation_id == conversation.id, Message.role == "user")
            .order_by(Message.created_at.desc()).limit(1)
        )
        if user_message is None:
            raise ApiError(400, "invalid_request", "Nothing to regenerate.")
        previous_meta = user_message.meta or {}
        if not (body.edit and text):  # an edited message keeps its files but is asked in its new words
            text = user_message.content
        attachments = [a for a in (previous_meta.get("attachments") or []) if a.get("content") is not None]
        file_ids = [str(f.get("file_id")) for f in (previous_meta.get("files") or []) + (previous_meta.get("image_files") or [])]
        carried_ids = [str(i.get("file_id")) for i in (previous_meta.get("context_images") or [])]
        mode = previous_meta.get("mode", mode) if body.mode == "auto" and not (body.edit and slash) else mode
        await session.execute(delete(Message).where(
            Message.conversation_id == conversation.id, Message.role == "assistant",
            Message.created_at > user_message.created_at,
        ))

    if len(text) > max_chars:
        raise ApiError(413, "too_long", f"That message is too long for your plan (max {max_chars:,} characters).")
    pasted_chars = sum(len(a["content"]) for a in attachments)
    if pasted_chars > max_files:
        raise ApiError(413, "files_too_large", f"Attached files are too large for your plan (max {max_files // 1000:,} KB of text).")

    # Uploaded files: images go to vision models as images, everything else as extracted text.
    notes: list[str] = []
    rows = await _load_uploads(session, user, file_ids, missing_ok=body.regenerate)
    image_rows = [r for r in rows if r.kind == "image"]
    image_limit = uploads.limits(plan.id)["images_per_message"]
    if len(image_rows) > image_limit:
        raise ApiError(413, "too_many_images", f"Your plan allows up to {image_limit} images per message.")
    images = await _image_payloads(user, image_rows, missing_ok=body.regenerate)
    file_atts = _file_attachments([r for r in rows if r.kind != "image"], max_files - pasted_chars, notes)

    # A follow-up question ("and what colour is the car?") still needs the image it is about.
    context_images: list[dict[str, Any]] = []
    # Said to the app, only one that is about the picture: it looks at the screen itself, and an old view of it misleads.
    if not images and conversation is not None and (body.regenerate or not body.hands_free or about_picture(text)):
        if carried_ids is None:
            recent = (await session.execute(
                select(Message.meta).where(Message.conversation_id == conversation.id, Message.role == "user")
                .order_by(Message.created_at.desc()).limit(CARRY_IMAGES_LOOKBACK // 2)
            )).scalars().all()
            for prior in recent:
                refs = (prior or {}).get("image_files") or (prior or {}).get("context_images") or []
                if refs:
                    carried_ids = [str(r.get("file_id")) for r in refs][:image_limit]
                    break
        if carried_ids:
            context_images = await _image_payloads(
                user, await _load_uploads(session, user, carried_ids, missing_ok=True), missing_ok=True)
    if sum(len(i["data"]) for i in images) > uploads.MAX_IMAGE_PAYLOAD:
        raise ApiError(413, "images_too_large", "These images are too large to send together. Send fewer at a time.")
    if sum(len(i["data"]) for i in images + context_images) > uploads.MAX_IMAGE_PAYLOAD:
        context_images = []

    if not text and not attachments and not file_atts and not images:
        raise ApiError(400, "empty", "Type a message first.")

    verdict = await moderation.check(
        "\n".join([text, *(a["content"][:20_000] for a in attachments + file_atts)]),
        openai_key=(registry.keys.acquire("openai").secret if registry.keys.has_usable("openai") else None),
        http=registry.http,
        images=images,  # images carried over from earlier turns were checked when they were sent
    )
    if not verdict.allowed:
        raise ApiError(400, "blocked", "This request goes against our usage policy, so it wasn't sent to any model.")

    tiers = tiers_for(user)
    if images or context_images:
        vision = model_router.rank("chat", "medium", tiers, settings_store.routing_weights(), require=("vision",))
        if not vision and images:
            reason = model_router.no_model_error("chat", tiers, ("vision",))
            raise ApiError(403 if reason.code == "upgrade_required" else 503, reason.code, reason.message,
                           {"upgrade": reason.code == "upgrade_required"})
        if not vision:
            context_images = []  # nothing can look at the old image; answer from the text alone
    all_images = images + context_images

    # History and the last generated website (for edits).
    is_new = conversation is None
    history: list[dict[str, Any]] = []
    previous_html = None
    if conversation is not None:
        history, previous_html = await build_history(
            session, conversation.id, plan, user.is_guest, before=user_message, user_id=user.id,
            file_budget=max(0, max_files - pasted_chars - sum(len(a["content"]) for a in file_atts)),
        )

    every_attachment = attachments + file_atts
    # Lumisk asked what to build: this message is the answer, unless it is about something else.
    prompt = text
    waiting: dict[str, str] | None = None
    reply = ""
    if conversation is not None and not slash and mode in ("auto", "chat", "website"):
        query = select(Message.meta).where(Message.conversation_id == conversation.id, Message.role == "assistant")
        if user_message is not None:
            query = query.where(Message.created_at < user_message.created_at)
        waiting = ((await session.scalar(query.order_by(Message.created_at.desc()).limit(1))) or {}).get("asked")
        reply = answers_questions(text) if waiting else ""
    building = bool(waiting) and reply == "answer"
    if building:
        prompt = f"{waiting['request']}\n\nMy answers to your questions: {text}"
        classification = classify(prompt, "website", every_attachment, images=len(all_images))
        classification.signals = ["you answered the questions", *classification.signals[1:]]
    else:
        classification = classify(text, mode if mode in MODE_INTENT else "auto", every_attachment, images=len(all_images))
    # "check my email", "post this on Instagram", "make a video about ...": the app the member connected for it does it.
    using: list[dict[str, Any]] = []
    timed = False
    media_base = ""
    if mode in ("auto", "chat", "agent") and not user.is_guest and not previous_html and not building:
        rows = (await session.execute(select(AppConnection).where(AppConnection.user_id == user.id, AppConnection.enabled.is_(True)))).scalars()
        mine = [{"slug": a.slug, "name": a.name, "tools": list(a.tools or [])} for a in rows]
        using = app_lib.about(text, mine)
        if mine and not using and conversation is not None and app_lib.goes_on(text):
            before = select(Message.meta).where(Message.conversation_id == conversation.id, Message.role == "assistant")
            last = await session.scalar(before.order_by(Message.created_at.desc()).limit(1))
            using = [a for a in mine if a["slug"] in app_lib.used_in((last or {}).get("agent"))]
            if not using:  # it was asked for but never got as far as the app
                using = app_lib.about(next((str(t["content"]) for t in reversed(history) if t["role"] == "user"), ""), mine)
        if (using and all(app_lib.covers_everything(a) for a in using) and wants_chat_app(text) and "business" not in text.lower()
                and bool(device_hub.online(user.id))):
            using = []  # Zapier only has WhatsApp Business: the member's own chats are on their computer
        timed = routines.asks_for_one(text)
    if (using or timed) and mode != "agent":
        mode_for_strategy = "agent"
    else:
        mode_for_strategy = mode
    strategy = "pipeline" if building else choose_strategy(classification.intent, mode_for_strategy, team, plan, user.is_guest, text,
                                                           previous_html)
    if strategy in ("single", "fusion", "image", "video") and not building and not body.model and not images:
        follow = media_follow_up(history, text)  # "make it portrait" after a video: make the video again, changed
        if follow is not None and strategy in ("single", "fusion"):
            strategy = classification.intent = follow[0]
        if follow is not None and strategy == follow[0]:
            media_base = follow[1]
    if strategy == "agent" and classification.intent in ("image", "video", "audio"):
        classification.intent = "code"  # the app makes it, not one of our models
    if strategy == "website_edit":
        classification.intent = "website_build"
    # "open youtube", "make a folder in my Documents": do it on the user's computer when one is connected.
    looking_up = not building and strategy != "agent" and (mode == "research" or (mode in ("auto", "chat") and bool(research.ASK.search(text)))) and (
        strategy in ("single", "fusion") and not user.is_guest and not images and not file_atts and bool(research.route(user.id)))
    pc_request = mode == "auto" and not building and not looking_up and strategy not in ("compare", "image", "video", "website_edit") and (
        wants_computer(text) or (body.hands_free and wants_action(text))
        or (not using and wants_chat_app(text) and not user.is_guest and bool(device_hub.online(user.id))))
    pc_offline = pc_request and (user.is_guest or not device_hub.online(user.id))
    # No computer yet, but Lumisk runs on this one: ask the person at it (Allow / Deny on its screen), then do it.
    connect_first = ""
    by_device = bool(getattr(request.state, "by_device", False))  # the Lumisk app: its computer was allowed long ago
    if pc_offline and connect_here.problem(user) is None:
        try:
            if await connect_here.allowed_before(session, user.id) and connect_here.try_resume(user.id):
                connect_first = "resume"  # allowed before: just start Link again, no question
            elif not by_device:
                connect_here.begin(user)
                connect_first = "ask"
            pc_offline = not connect_first
        except OSError:
            pass
    if pc_request and not pc_offline:
        strategy = "agent"
    elif looking_up:
        strategy = "research"
        classification.intent = "research"

    # "Let's build a website" and nothing else: ask what it is for instead of building a guess.
    asked: dict[str, str] | None = None
    if strategy == "pipeline" and not building and needs_details(text) and not getattr(request.state, "scheduled", False):
        told_before = sum(len(str(t["content"])) for t in history if t["role"] == "user") > 60
        if not (told_before or every_attachment or all_images or previous_html or start_in or (conversation and conversation.project_id)):
            asked = {"kind": "app" if wants_app(text) else "website", "request": text[:2_000]}
    elif waiting and reply == "question" and strategy == "single":
        asked = waiting  # they asked something back: the next message can still be the answer
    if asked is not None and asked is not waiting:
        strategy = "single"
        classification.intent, classification.difficulty = "chat", "medium"
        classification.signals = ["needs a few details first"]

    pinned = body.model if body.model and body.model in registry.models else None
    if pinned and registry.models[pinned].tier not in tiers:
        raise ApiError(403, "upgrade_required", f"{registry.models[pinned].display_name} needs a paid plan.", {"upgrade": True})
    if pinned and strategy == "compare":
        pinned = None  # Compare means several models side by side
    if pinned:
        # A model the user picked works alone. Models working together (Team, an image model, a vision
        # model reading images for it) is what Auto is for.
        picked = registry.models[pinned]
        if "text" not in picked.capabilities and "image_gen" in picked.capabilities:
            strategy = "image"  # an image model was picked: whatever is typed is the picture to paint
            classification.intent = "image"
            asked = None
        elif strategy == "fusion":
            strategy = "single"
            notes.append(f"Team mode works with Auto, so {picked.display_name} answered on its own.")
        elif strategy == "image" and "image_gen" not in picked.capabilities:
            strategy = "single"
            classification.intent = "chat"
            notes.append(f"{picked.display_name} can't create images, so it answered in text. Choose Auto to create images.")
        if "vision" not in picked.capabilities:
            if images:
                raise ApiError(400, "model_cant_see", f"{picked.display_name} can't read images. "
                                                      "Pick a model with the eye icon, or choose Auto.")
            all_images = []  # images from earlier turns: answer from the conversation text instead
    if context_images and all_images:
        notes.append("Your earlier image was sent again so the model could see what you're asking about.")
    auto_team = strategy == "single" and asked is None and wants_auto_team(
        classification.intent, classification.difficulty, mode, plan, user, pinned, body.voice)
    if auto_team:
        strategy = "fusion"

    # Reserve credits (members) or use one free try (guests).
    task_id = uid()
    reserved = 0
    if user.is_guest:
        result = await session.execute(
            update(User).where(User.id == user.id, User.trial_remaining > 0)
            .values(trial_remaining=User.trial_remaining - 1).returning(User.trial_remaining)
            .execution_options(synchronize_session=False)
        )
        left = result.scalar_one_or_none()
        if left is None:
            await session.rollback()
            raise ApiError(402, "trial_over", "You've used your free tries. Create a free account to get 50 credits and keep going.",
                           {"signup": True})
        user.trial_remaining = left
    else:
        await credits.daily_grant(session, user, plan)
        if auto_team and await credits.balance_of(session, user.id) < credits_for(0.0, classification.intent, "fusion"):
            strategy, auto_team = "single", False  # not enough for a team: one model answers as usual
        needed = credits_for(0.0, classification.intent, strategy)
        cap = settings.free_daily_credit_cap
        if cap > 0 and plan.id == "free" and not user.is_admin:
            used = await credits.spent_today(session, user.id)
            if used + needed > cap:
                await session.rollback()
                raise ApiError(429, "daily_cap",
                               f"Free accounts can use up to {cap} credits a day and you've used {used} today. "
                               "The limit resets at midnight UTC, or upgrade for more.",
                               {"used": used, "cap": cap, "upgrade": True})
        try:
            reserved = await credits.reserve(session, user.id, max(RESERVE.get(strategy, 8), needed), task_id, needed)
        except credits.InsufficientCredits as exc:
            await session.rollback()
            raise ApiError(402, "insufficient_credits",
                           f"This needs at least {exc.needed} credits and you have {exc.balance}.",
                           {"balance": exc.balance, "needed": exc.needed, "upgrade": True}) from None

    if conversation is None:
        conversation = Conversation(user_id=user.id, title=make_title(text, every_attachment + images),
                                    mode="website" if strategy in ("pipeline", "website_edit") else mode,
                                    project_id=None if body.temporary else start_in, temporary=body.temporary)
        session.add(conversation)
        await session.flush()
    project, project_docs = await project_context(session, conversation.project_id)
    if user_message is None:
        meta: dict[str, Any] = {
            "mode": mode, "team": team or None,
            "attachments": [{"name": a["name"], "size": a.get("size") or len(a["content"]), "content": a["content"]}
                            for a in attachments] or None,
            # Uploads are stored once; messages keep references, so deleting a file removes it everywhere.
            "files": [{"file_id": a["file_id"], "name": a["name"], "kind": a["kind"], "size": a["size"]}
                      for a in file_atts] or None,
            "image_files": _image_refs(images) or None,
            "context_images": _image_refs(context_images) or None,
            "voice": True if body.voice else None,
            "repo_ids": [r for r in body.repo_ids if FILE_ID.match(r)] or None,
        }
        user_message = Message(id=uid(), conversation_id=conversation.id, role="user", content=text,
                               meta={k: v for k, v in meta.items() if v is not None})
        session.add(user_message)
    elif user_message.content != text:
        user_message.content = text
    session.add(Task(id=task_id, user_id=user.id, conversation_id=conversation.id, intent=classification.intent,
                     difficulty=classification.difficulty, strategy=strategy, status="running", credits_reserved=reserved))
    await session.commit()

    if strategy == "agent":
        budget = settings.agent_budget_s
    elif strategy == "research":
        budget = max(300, settings.request_budget_s)
    else:
        budget = settings.build_budget_s if strategy in ("pipeline", "website_edit") else settings.request_budget_s
    if settings.max_run_s:
        budget = min(budget, settings.max_run_s)
    ctx = ChatContext(
        task_id=task_id, user_id=user.id, is_guest=user.is_guest, is_admin=user.is_admin, plan=plan,
        conversation_id=conversation.id, user_message_id=user_message.id, prompt=prompt, history=history,
        attachments=every_attachment, classification=classification, strategy=strategy, tiers=tiers,
        weights=spoken_weights(settings_store.routing_weights()) if (body.hands_free or body.voice) and strategy in ("single", "agent")
        else settings_store.routing_weights(), reserved=reserved, pinned_model=pinned,
        previous_html=previous_html, budget_s=float(budget), images=all_images, notes=notes,
        plugins=plugin_set.enabled_for(user.prefs), tz=body.tz,
        voice=body.voice or bool((user_message.meta or {}).get("voice")),  # a regenerated voice turn stays spoken
        auto_team=auto_team,
        instructions="" if user.is_guest else str((user.prefs or {}).get("instructions") or ""),
        project_instructions=project.instructions if project else "",
        style="" if body.style in (None, "normal") else str(body.style),
    )
    if strategy != "agent" and not user.is_guest:
        missing = app_lib.missing_for(text)
        if missing:
            ctx.context_blocks.append(missing)
    # It looks like talk, but a computer is connected: the reading step may find that something has to be done there.
    if (strategy == "single" and mode == "auto" and asked is None and not pinned and not using and not building and not user.is_guest
            and (body.hands_free or classification.intent == "chat") and bool(device_hub.online(user.id))
            and reserved >= credits_for(0.0, "chat", "agent")):
        ctx.may_act = True
        ctx.act_budget_s = float(min(settings.agent_budget_s, settings.max_run_s or settings.agent_budget_s))
        if not is_new:
            before = select(Message.meta).where(Message.conversation_id == conversation.id, Message.role == "assistant")
            last = await session.scalar(before.order_by(Message.created_at.desc()).limit(1))
            ctx.after_job = (last or {}).get("strategy") == "agent"
    ctx.asked = asked
    if asked is not None and asked is not waiting:
        ctx.context_blocks.append(ask_first(asked["kind"]))
    ctx.connect_first = connect_first
    ctx.may_ask_to_connect = not by_device
    ctx.pc_job = pc_request
    already = [n for n in (re.sub(r"[^\w .+&'-]", "", str(o))[:60].strip() for o in body.opened) if n]
    if already and not user.is_guest:
        ctx.context_blocks.append(opened_block(already))
    if strategy == "research":
        ctx.plugins = ctx.plugins - {"web_search"}  # it does its own searching
    ctx.hands_free = body.hands_free and not body.trust_voice
    ctx.spoken = bool(body.hands_free or body.voice)
    ctx.media_base = media_base  # someone is waiting to hear it: quiet models are given up on sooner
    ctx.connect_label = connect_here.label_for(user)
    ctx.repo_ids = [r for r in (body.repo_ids or (user_message.meta or {}).get("repo_ids") or []) if FILE_ID.match(str(r))][:3]
    if pc_offline:
        ctx.context_blocks.append(PC_OFFLINE_GUEST if user.is_guest else PC_OFFLINE)
        notes.append("To let Lumisk do things on your computer, connect it in Settings, Your computers (Lumisk Link)."
                     if not user.is_guest else "Doing things on your computer needs a free account and Lumisk Link.")
    if project is not None and project_docs:
        ctx.context_blocks.append(project_knowledge_block(
            project.name, [(d.name, d.content) for d in project_docs], PROJECT_CONTEXT_CHARS))
    em = Emitter()
    em.emit("meta", task_id=task_id, conversation_id=conversation.id, user_message_id=user_message.id,
            title=conversation.title, new_conversation=is_new, guest=user.is_guest,
            trial_remaining=user.trial_remaining if user.is_guest else None, reserved=reserved, mode=mode,
            strategy=strategy, temporary=conversation.temporary)
    await session.commit()  # hands the database connection back: the answer can stream for minutes
    pipeline.start(ctx, em)

    response = StreamingResponse(_stream(em, request), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no",
    })
    if new_token:
        set_session_cookie(response, new_token)
    return response


@router.post("/chat/stop/{task_id}")
async def stop(task_id: str, user: User = Depends(require_app_user)) -> dict[str, bool]:
    running = pipeline.RUNNING.get(task_id)
    if running is None and settings.hosted:  # another engine may be working on it
        return {"stopped": await pipeline.ask_to_stop(task_id, user.id)}
    if running is None or running[1] != user.id:
        return {"stopped": False}
    running[0].cancel()
    return {"stopped": True}


@router.post("/chat/enhance")
async def enhance(body: EnhanceIn, user: User = Depends(require_user)) -> dict[str, Any]:
    """Prompt enhancer: a fast, cheap model rewrites the prompt (free, rate limited)."""
    require_confirmed_email(user)
    await enforce(f"enhance:{user.id}", 3 if user.is_guest else 10, 60)
    plan = plan_for(user.plan_id, user.is_guest)
    classification = classify(body.message)
    ranked = model_router.rank("document", "easy", tiers_for(user), settings_store.routing_weights(), role="enhancer",
                               input_tokens=len(body.message) // 4 + 300, output_tokens=800)
    if not ranked:
        raise ApiError(503, "no_model", "No model is available to enhance prompts right now.")
    ctx = ChatContext(
        task_id=f"enh-{uuid.uuid4().hex[:12]}", user_id=user.id, is_guest=user.is_guest, is_admin=user.is_admin,
        plan=plan, conversation_id="", user_message_id="", prompt=body.message, history=[], attachments=[],
        classification=classification, strategy="single", tiers=tiers_for(user), weights=settings_store.routing_weights(),
        budget_s=25.0,
    )
    req = GenerateRequest(messages=[{"role": "user", "content": body.message}], system=system_prompt("document", role="enhancer"),
                          max_tokens=800, difficulty="easy", intent=classification.intent, role="enhancer",
                          metadata={"prompt": body.message})
    try:
        res = await Executor(ctx, Emitter()).run(req, ranked[:3], stream=False, announce=False, max_attempts=2)
    except AllModelsFailed:
        raise ApiError(503, "busy", "The enhancer is busy. Try again in a moment.") from None
    await _store_usage(ctx.usage, user.id)
    improved = res.text.strip().strip('"').strip()
    return {"prompt": improved, "model": res.model.display_name}


async def _store_usage(records: list[UsageRecord], user_id: str) -> None:
    from ..db import SessionLocal
    from ..models import UsageEvent

    async with SessionLocal() as session:
        for u in records:
            session.add(UsageEvent(user_id=user_id, model_id=u.model_id, provider_id=u.provider_id, role=u.role,
                                   input_tokens=u.input_tokens, output_tokens=u.output_tokens, cost_usd=u.cost_usd,
                                   latency_ms=u.latency_ms, ttft_ms=u.ttft_ms, success=u.success, error_kind=u.error_kind))
            spend_guard.record(u.provider_id, u.cost_usd)
        await session.commit()


def opened_block(names: list[str]) -> str:
    """Done on their computer while they were still speaking, so the job carries on from there."""
    return (f"While they were still speaking, the Lumisk app already opened {', '.join(names)} on their computer, and it is "
            "in front now. Don't open it again: carry on from there.")


def ask_first(kind: str) -> str:
    thing = "an app" if kind == "app" else "a website"
    about = ("what it should do, who will use it, and the few things it must have" if kind == "app" else
             "what it is for and its name, what visitors should do there, and the look or sections they want")
    return (f"<lumisk_note>The user wants {thing} but hasn't said enough to make the right one. Don't build it now, write no code and "
            "don't lay out a plan. In the user's own language and in simple words: one friendly sentence, then two or three short numbered "
            f"questions about what is still missing ({about}). Under each question give two or three example answers in one line. Don't ask "
            "what they already said. End with one line saying they can answer in a few words, or say \"you decide\" and you will choose "
            "and start building.</lumisk_note>")


# The user asked for something on their own computer, but none is connected (Lumisk Link).
PC_OFFLINE = (
    "<lumisk_note>The user is asking Lumisk to do this on their own computer. Lumisk CAN do that through Lumisk Link, "
    "but no computer of theirs is connected right now. Don't say Lumisk can't control computers. In one or two short "
    "sentences say it will work once their computer is connected: Settings, Your computers, Connect a computer, then "
    "run the two commands shown there and keep Lumisk Link running. Then, briefly, how to do it by hand meanwhile."
    "</lumisk_note>"
)
PC_OFFLINE_GUEST = (
    "<lumisk_note>The user is asking Lumisk to do this on their own computer. That works through Lumisk Link, which "
    "needs a free Lumisk account. Say so in one sentence, then briefly how to do it by hand.</lumisk_note>"
)