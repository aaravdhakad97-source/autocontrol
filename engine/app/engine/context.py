"""Per-request state shared by the pipeline, strategies and executor."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Coroutine

from ..plans import Plan
from .classifier import Classification
from .prompts import attachments_block

_background: set[asyncio.Task[Any]] = set()

VOICE_NOTE = ("(The user is talking to you by voice and your reply will be read aloud. Answer like a person speaking: "
              "short and natural, usually one to four sentences, no Markdown, lists, tables, links or code unless "
              "they ask for them. Offer to go deeper instead of covering everything. Their words were written down by speech recognition, so some may "
              "be wrong: when a word makes no sense, take the similar-sounding one that fits the conversation, and go on without mentioning it.)")


def spawn(coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
    """Fire-and-forget with a strong reference (so the task isn't garbage collected)."""
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)
    return task


@dataclass
class UsageRecord:
    model_id: str
    provider_id: str
    role: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int
    ttft_ms: int | None
    success: bool
    error_kind: str | None = None


@dataclass
class ChatContext:
    task_id: str
    user_id: str
    is_guest: bool
    is_admin: bool
    plan: Plan
    conversation_id: str
    user_message_id: str
    prompt: str
    history: list[dict[str, Any]]
    attachments: list[dict[str, Any]]
    classification: Classification
    strategy: str
    tiers: frozenset[str]
    weights: dict[str, float]
    reserved: int = 0
    pinned_model: str | None = None
    previous_html: str | None = None
    budget_s: float = 180.0
    started: float = field(default_factory=time.monotonic)
    usage: list[UsageRecord] = field(default_factory=list)
    fallbacks: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    models_used: list[str] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)
    routing_ms: int = 0
    stopped: bool = False
    # Attached images: {"name", "mime", "data" (base64), "width", "height"}. Sent to vision models only.
    images: list[dict[str, Any]] = field(default_factory=list)
    # Extra context gathered before the answer (plugins, image notes), each already framed as data.
    context_blocks: list[str] = field(default_factory=list)
    image_notes: str = ""  # a vision model's description of the images, for models that can't see them
    plugins: frozenset[str] = frozenset()  # plugins this user has on (and the server allows)
    tz: str | None = None  # the browser's IANA time zone, for the clock plugin
    sources: list[dict[str, Any]] = field(default_factory=list)  # numbered web sources shown under the answer
    tools_used: list[str] = field(default_factory=list)
    voice: bool = False  # the user is talking by voice: the answer will be read aloud
    read_outside: bool = False  # this job read text from outside (a page, an app, a download): risky actions ask first
    made_files: set[str] = field(default_factory=set)  # files this job made on the computer: it may change its own work
    hands_free: bool = False  # spoken to the Lumisk app (hey Lumisk): deleting and running commands always ask first
    media_base: str = ""  # changing the last picture or video: what was asked for before
    spoken: bool = False  # said out loud (the app or voice chat): someone is waiting, so speed matters more
    may_act: bool = False  # it looks like talk, but a computer is connected: the reading step may turn it into a job there
    after_job: bool = False  # the last answer did something on the computer, so "the second one" is probably about that
    act_budget_s: float = 0.0  # the time a job gets, if it turns out to be one
    pc_job: bool = False  # something to do on the user's computer: many quick steps, so fast models go first
    auto_team: bool = False  # Team mode was picked by the engine (a hard question), not by the user
    instructions: str = ""  # the user's saved preferences for every answer (Settings → Custom instructions)
    local_skipped: str = ""  # a local model Auto didn't load because this computer was low on memory
    project_instructions: str = ""  # the chat's project: instructions every answer in it follows
    style: str = ""  # response style the user chose (concise, explanatory, formal); "" = normal
    skill_blocks: list[str] = field(default_factory=list)  # skills that apply to this message (<skill> blocks)
    skills_used: list[str] = field(default_factory=list)  # their names, for the message's meta
    asked: dict[str, str] | None = None  # this answer only asks what to build: {"kind": "website" | "app", "request": their words}
    understood: dict[str, Any] = field(default_factory=dict)  # the reading step's own words, shown above what was built
    task_brief: str = ""  # the engine's reading of what the user wants (understand step)
    photo_queries: list[str] = field(default_factory=list)  # website: what to search stock photos for (understand step)
    photos: list[dict[str, str]] = field(default_factory=list)  # website: the photos the builder was given
    repo_ids: list[str] = field(default_factory=list)  # GitHub repos attached to this message
    apps: list[Any] = field(default_factory=list)  # the user's connected apps (MCP servers) for Agent mode
    devices: list[Any] = field(default_factory=list)  # the user's computers online in Lumisk Link (devices_hub.LiveDevice)
    connect_first: str = ""  # "ask": an Allow / Deny window is open on this computer; "resume": Link is restarting
    may_ask_to_connect: bool = True  # False for the Lumisk app: only the signed-in website may open that window
    connect_label: str = ""  # the account named in that window, if it has to ask after all

    IMAGE_TOKENS = 1_600  # rough cost of one image for routing estimates

    @property
    def intent(self) -> str:
        return self.classification.intent

    @property
    def difficulty(self) -> str:
        return self.classification.difficulty

    @property
    def deadline(self) -> float:
        return self.started + self.budget_s

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def request_text(self) -> str:
        """The user's words, or a sensible default when they only sent files or images."""
        if self.prompt.strip():
            return self.prompt
        if self.images:
            return "Describe this image." if len(self.images) == 1 else "Describe these images."
        if self.attachments:
            return "Summarize the attached file and point out anything important." if len(self.attachments) == 1 \
                else "Summarize the attached files and point out anything important."
        return self.prompt

    def user_content(self) -> str:
        parts = []
        if self.attachments:
            parts.append(attachments_block(self.attachments))
        parts.extend(self.context_blocks)
        if self.voice and self.strategy not in ("pipeline", "website_edit", "research"):  # those make something to look at
            parts.append(VOICE_NOTE)
        parts.append(self.request_text())
        return "\n\n".join(p for p in parts if p)

    def messages(self, content: str | None = None, with_history: bool = True, images: bool = True) -> list[dict[str, Any]]:
        """History plus the new user turn. Images ride on the user turn under an "images" key, which
        each provider adapter converts to its own format (models without vision never get them)."""
        turns = list(self.history) if with_history else []
        turn: dict[str, Any] = {"role": "user", "content": content if content is not None else self.user_content()}
        if images and self.images:
            turn["images"] = self.images
        turns.append(turn)
        return turns

    def input_tokens(self) -> int:
        chars = len(self.user_content()) + sum(len(str(m.get("content", ""))) for m in self.history)
        return chars // 4 + 400 + len(self.images) * self.IMAGE_TOKENS

    def needs(self) -> tuple[str, ...]:
        """Capabilities a model must have to take this request as it stands."""
        return ("vision",) if self.images else ()

    def cost_usd(self) -> float:
        return sum(u.cost_usd for u in self.usage)

    def use_model(self, model_id: str) -> None:
        if model_id not in self.models_used:
            self.models_used.append(model_id)
