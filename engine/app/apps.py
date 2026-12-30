"""The apps a member connected (MCP servers): the ones on offer, staying signed in, which tools fit a request, and which
actions ask first.

Reading is free. Anything that changes something outside Lumisk (send, post, upload, create) shows Allow / Deny, until
the member switches "work without asking" on for that app. Deleting and paying always ask.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from . import mcp, mcp_oauth
from .db import SessionLocal
from .models import AppConnection
from .security import decrypt_secret, encrypt_secret

# Servers that answered on 2026-12-23. "signin": they let a new app register itself; "google": needs the owner's
# Google client id; "token": paste an access token; "none": open to everyone.
CATALOG: list[dict[str, str]] = [
    {"id": "zapier", "name": "Zapier", "url": "https://mcp.zapier.com/api/v1/connect", "auth": "signin", "group": "Everything",
     "about": "Gmail, WhatsApp Business, YouTube uploads, Instagram, Sheets and thousands more, through your Zapier account."},
    {"id": "composio", "name": "Composio", "url": "https://connect.composio.dev/mcp", "auth": "signin", "group": "Everything",
     "about": "One sign-in for hundreds of apps: mail, chat, social, files."},
    {"id": "make", "name": "Make", "url": "https://mcp.make.com", "auth": "signin", "group": "Everything",
     "about": "Run the automations you built in Make."},
    {"id": "gmail", "name": "Gmail", "url": "https://gmailmcp.googleapis.com/mcp/v1", "auth": "google", "group": "Mail and calendar",
     "about": "Read, search, label and draft your email."},
    {"id": "google-calendar", "name": "Google Calendar", "url": "https://calendarmcp.googleapis.com/mcp/v1", "auth": "google",
     "group": "Mail and calendar", "about": "See your day, find free time and add events."},
    {"id": "google-drive", "name": "Google Drive", "url": "https://drivemcp.googleapis.com/mcp/v1", "auth": "google", "group": "Files and notes",
     "about": "Find, read and add files."},
    {"id": "heygen", "name": "HeyGen", "url": "https://mcp.heygen.com/mcp/v1/", "auth": "signin", "group": "Video and design",
     "about": "Make videos with a presenter from a script."},
    {"id": "invideo", "name": "invideo", "url": "https://mcp.invideo.io/mcp", "auth": "signin", "group": "Video and design",
     "about": "Make a finished video from a sentence."},
    {"id": "fal", "name": "fal", "url": "https://mcp.fal.ai/mcp", "auth": "signin", "group": "Video and design",
     "about": "Video, image and sound models. Paid per use on your fal account."},
    {"id": "replicate", "name": "Replicate", "url": "https://mcp.replicate.com/mcp", "auth": "signin", "group": "Video and design",
     "about": "Thousands of video, image and audio models. Paid per use."},
    {"id": "canva", "name": "Canva", "url": "https://mcp.canva.com/mcp", "auth": "signin", "group": "Video and design",
     "about": "Create, find and export designs."},
    {"id": "cloudinary", "name": "Cloudinary", "url": "https://asset-management.mcp.cloudinary.com/mcp", "auth": "signin",
     "group": "Video and design", "about": "Store and organise images and videos."},
    {"id": "buffer", "name": "Buffer", "url": "https://mcp.buffer.com/mcp", "auth": "signin", "group": "Social",
     "about": "Plan and publish posts to your social channels."},
    {"id": "notion", "name": "Notion", "url": "https://mcp.notion.com/mcp", "auth": "signin", "group": "Files and notes",
     "about": "Search, write and update your pages."},
    {"id": "airtable", "name": "Airtable", "url": "https://mcp.airtable.com/mcp", "auth": "signin", "group": "Files and notes",
     "about": "Read and update your tables."},
    {"id": "todoist", "name": "Todoist", "url": "https://ai.todoist.net/mcp", "auth": "signin", "group": "Work",
     "about": "Add, find and finish tasks."},
    {"id": "clickup", "name": "ClickUp", "url": "https://mcp.clickup.com/mcp", "auth": "signin", "group": "Work",
     "about": "Tasks, docs and time tracking."},
    {"id": "monday", "name": "monday.com", "url": "https://mcp.monday.com/mcp", "auth": "signin", "group": "Work",
     "about": "Boards, items and updates."},
    {"id": "linear", "name": "Linear", "url": "https://mcp.linear.app/mcp", "auth": "signin", "group": "Work",
     "about": "Issues, projects and cycles."},
    {"id": "atlassian", "name": "Jira and Confluence", "url": "https://mcp.atlassian.com/v1/mcp", "auth": "signin", "group": "Work",
     "about": "Tickets and team pages."},
    {"id": "intercom", "name": "Intercom", "url": "https://mcp.intercom.com/mcp", "auth": "signin", "group": "Work",
     "about": "Customer conversations and contacts."},
    {"id": "github", "name": "GitHub", "url": "https://api.githubcopilot.com/mcp/", "auth": "token", "group": "Building",
     "about": "Repositories, issues and pull requests. Paste a personal access token."},
    {"id": "supabase", "name": "Supabase", "url": "https://mcp.supabase.com/mcp", "auth": "signin", "group": "Building",
     "about": "Databases, tables and logs of your projects."},
    {"id": "sentry", "name": "Sentry", "url": "https://mcp.sentry.dev/mcp", "auth": "signin", "group": "Building",
     "about": "Look into errors from your apps."},
    {"id": "webflow", "name": "Webflow", "url": "https://mcp.webflow.com/mcp", "auth": "signin", "group": "Building",
     "about": "Edit your sites and their content."},
    {"id": "wix", "name": "Wix", "url": "https://mcp.wix.com/mcp", "auth": "signin", "group": "Building",
     "about": "Manage your Wix sites."},
    {"id": "stripe", "name": "Stripe", "url": "https://mcp.stripe.com", "auth": "signin", "group": "Building",
     "about": "Look up customers and payments. Anything with money asks first."},
    {"id": "deepwiki", "name": "DeepWiki", "url": "https://mcp.deepwiki.com/mcp", "auth": "none", "group": "Knowledge",
     "about": "Ask questions about public GitHub projects."},
    {"id": "microsoft-learn", "name": "Microsoft Learn", "url": "https://learn.microsoft.com/api/mcp", "auth": "none", "group": "Knowledge",
     "about": "Search Microsoft's official docs and code samples."},
    {"id": "hugging-face", "name": "Hugging Face", "url": "https://huggingface.co/mcp", "auth": "none", "group": "Knowledge",
     "about": "Find AI models, datasets and papers."},
    {"id": "cloudflare-docs", "name": "Cloudflare Docs", "url": "https://docs.mcp.cloudflare.com/mcp", "auth": "none", "group": "Knowledge",
     "about": "Search Cloudflare's documentation."},
    {"id": "aws-knowledge", "name": "AWS Knowledge", "url": "https://knowledge-mcp.global.api.aws", "auth": "none", "group": "Knowledge",
     "about": "Search AWS documentation and guides."},
]

# ------------------------------------------------------------------ staying signed in
_locks: dict[str, asyncio.Lock] = {}


async def fresh_token(app_id: str, force: bool = False) -> str | None:
    """The app's token, renewed when it's about to run out (or when the app just refused it)."""
    async with _locks.setdefault(app_id, asyncio.Lock()):  # a refresh token often works once: never use it twice
        async with SessionLocal() as session:
            app = await session.get(AppConnection, app_id)
            if app is None:
                return None
            token = decrypt_secret(app.token_enc) if app.token_enc else None
            raw = decrypt_secret(app.oauth_enc) if app.oauth_enc else None
            if not raw:
                return token
            sign_in = mcp_oauth.SignIn.load(raw)
            if not force and token and (not sign_in.expires_at or sign_in.expires_at > time.time() + 90):
                return token
            try:
                token = await mcp_oauth.refresh(sign_in)
            except mcp.McpNeedsSignIn:
                app.status = "Sign in again to keep using this app."
                await session.commit()
                raise
            app.token_enc, app.oauth_enc = encrypt_secret(token), encrypt_secret(sign_in.dump())
            await session.commit()
            return token


# ------------------------------------------------------------------ what asks first
_READS = {"get", "list", "search", "read", "find", "fetch", "query", "describe", "lookup", "retrieve", "view", "show", "check", "count",
          "status", "summarize", "summary", "browse", "ask", "explain", "preview", "docs", "documentation", "info", "whoami", "inspect", "discover"}
_WRITES = {"send", "create", "update", "write", "post", "publish", "upload", "add", "set", "edit", "modify", "insert", "append", "move",
           "copy", "rename", "reply", "forward", "schedule", "generate", "make", "render", "draft", "label", "archive", "mark", "assign",
           "invite", "share", "submit", "import", "export", "install", "deploy", "enable", "disable", "start", "stop", "trigger", "apply",
           "merge", "close", "open", "complete", "put", "patch", "save", "sync", "react", "comment", "book", "register", "connect", "replace"}
_GRAVE = {"delete", "remove", "trash", "destroy", "purge", "wipe", "drop", "erase", "clear", "unpublish", "revoke", "cancel", "pay",
          "payment", "purchase", "buy", "charge", "refund", "transfer", "withdraw", "payout", "checkout", "order", "subscribe"}


def _parts(name: str) -> set[str]:
    return {p.lower() for p in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name)}


# "execute_zapier_write_action", "run_tool": one tool that does anything, so only its arguments say what.
_GENERAL = {"run", "execute", "call", "invoke", "perform", "request", "proxy", "action", "actions"}
_CODE = {"bash", "shell", "workbench", "sql", "migration", "code"}  # runs whatever it is given
# After a reading word these are things, not deeds: "get_order", "get_workflow_draft", "get_trigger_fields".
_THINGS = {"order", "payment", "payout", "refund", "draft", "post", "comment", "label", "trigger", "schedule", "run", "export", "import",
           "share", "book", "render", "copy", "code", "sql", "migration"}
_JOINS = {"and", "or", "then"}  # "get_or_create" does more than read
_SAYS_WHAT = re.compile(r"action|tool|operation|method|instruction|command|slug|endpoint|task|goal|prompt", re.I)
_SAYS_WHERE = re.compile(r"action|tool|operation|method|slug|endpoint|app\b|app_|api\b|service|connection|account", re.I)


def is_general(tool: dict[str, Any]) -> bool:
    return bool(_parts(str(tool.get("name") or "")) & _GENERAL)


def _texts(value: Any, key: str = "") -> list[tuple[str, str]]:
    """Every (field, text) in the arguments, nested ones too."""
    if isinstance(value, dict):
        return [pair for k, v in value.items() for pair in _texts(v, str(k))]
    if isinstance(value, list):
        return [pair for v in value for pair in _texts(v, key)]
    return [(key, str(value))] if isinstance(value, (str, int)) and not isinstance(value, bool) else []


def grave(tool: dict[str, Any], arguments: dict[str, Any] | None = None) -> bool:
    """Deletes something, spends money or runs code."""
    parts = _parts(str(tool.get("name") or ""))
    if parts & (_GRAVE | _CODE):
        return True
    for key, text in _texts(arguments or {}):
        code_name = len(text) < 80 and " " not in text.strip()  # "gmail_delete_email"
        says_what = is_general(tool) and _SAYS_WHAT.search(key)
        if (code_name or says_what) and _parts(text) & _GRAVE:
            return True
        if says_what and re.search(r"\bcode[ _-]?action", text, re.I):  # a home-made action: its name proves nothing
            return True
    return False


def permission(tool: dict[str, Any], arguments: dict[str, Any]) -> tuple[str, bool]:
    """(what "Allow for this chat" covers, whether it may only be allowed once). For a general tool it covers the
    one action in its arguments; when those don't name it, every call asks."""
    name = str(tool.get("name") or "")
    if grave(tool, arguments):
        return name, True
    if not is_general(tool):
        return name, False
    named = sorted(f"{k}={v.strip().lower()}" for k, v in _texts(arguments) if v.strip() and len(v) < 120 and _SAYS_WHERE.search(k))
    if not any(re.search(r"action|tool|operation|slug", n.partition("=")[0], re.I) for n in named):
        return name, True
    return f"{name}({'; '.join(named)})", False


def reads_only(tool: dict[str, Any]) -> bool:
    name = str(tool.get("name") or "")
    parts = _parts(name)
    first = re.match(r"[A-Z]?[a-z]+", name)
    if first and first.group(0).lower() in _READS and not parts & _JOINS and tool.get("read_only") is not False:
        parts -= _THINGS
    if parts & (_WRITES | _GRAVE) or tool.get("read_only") is False:
        return False
    if parts & {"run", "execute"} and "read" not in parts:
        return False
    return bool(parts & _READS) or tool.get("read_only") is True


# Without this argument the tool only answers with a page where the member can sign in: nothing changes.
_ONLY_A_LINK = {"manage_zapier_connections": "default_connection_id"}


def must_ask(app: dict[str, Any], tool: dict[str, Any], arguments: dict[str, Any]) -> bool:
    changes = _ONLY_A_LINK.get(str(tool.get("name") or ""))
    if reads_only(tool) or (changes and changes not in arguments):
        return False
    return not app.get("auto") or grave(tool, arguments)


def describe(app: dict[str, Any], tool: dict[str, Any], arguments: dict[str, Any]) -> str:
    """What the member reads on the Allow / Deny card: the action and everything it will use."""
    words = re.sub(r"[_\-.]+", " ", str(tool["name"])).strip()
    lines = [f"{app['name']}: {words}"]
    for key, value in list(arguments.items())[:14]:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        lines.append(f"{key}: {text[:700]}{'…' if len(text) > 700 else ''}")
    if len(arguments) > 14:
        lines.append(f"…and {len(arguments) - 14} more fields")
    return "\n".join(lines)[:4_000]


# ------------------------------------------------------------------ calling
def full_name(written: str, apps: list[dict[str, Any]]) -> str:
    """"app.search", "Zapier.search" or just "search", as models write it: the "slug.tool" it means. A tool of an app that
    isn't connected stays as it is: "slack.send" must never become another app's send."""
    front, dot, tool = written.strip().partition(".")
    if any(a["slug"] == front for a in apps):
        return written.strip()
    named = [a for a in apps if front.lower() in (a["slug"].lower(), a["name"].lower())]
    if dot and not named and front.lower() not in ("app", "apps", "tool", "tools", "mcp"):
        return written.strip()
    tool = tool if dot else front
    owners = named or [a for a in apps if (tool == "help" and len(apps) == 1) or any(t.get("name") == tool for t in a["tools"])]
    return f"{owners[0]['slug']}.{tool}" if len(owners) == 1 else written.strip()


def tidy(arguments: dict[str, Any], schema: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """(arguments with obvious slips fixed, what is still wrong)."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict):
        return arguments, ""
    out = dict(arguments)
    lower = {k.lower().replace("_", ""): k for k in props}
    for key in list(out):
        if key not in props and lower.get(key.lower().replace("_", "")) not in (None, *out):
            out[lower[key.lower().replace("_", "")]] = out.pop(key)
    for key, value in out.items():
        kind = props.get(key, {}).get("type") if isinstance(props.get(key), dict) else None
        if kind == "array" and isinstance(value, str) and not value.lstrip().startswith("["):
            out[key] = [value]
        elif isinstance(value, str) and kind in ("integer", "number", "boolean", "array", "object"):
            try:
                out[key] = json.loads(value.lower() if kind == "boolean" else value)
            except ValueError:
                pass
        elif kind == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = str(value)
    missing = [k for k in schema.get("required") or [] if k not in out]
    unknown = [k for k in out if k not in props] if schema.get("additionalProperties") is False else []
    wrong = []
    if missing:
        wrong.append("missing: " + ", ".join(missing))
    if unknown:
        wrong.append("not known: " + ", ".join(unknown))
    return out, "; ".join(wrong)


async def call(app: dict[str, Any], tool: str, arguments: dict[str, Any]) -> tuple[bool, str]:
    """Call a tool, renewing the sign-in once when the app says it ran out."""
    try:
        return await mcp.call_tool(app["url"], app["token"], tool, arguments)
    except mcp.McpNeedsSignIn:
        if not app.get("signed_in") or not app.get("id"):
            raise
        app["token"] = await fresh_token(app["id"], force=True)
        return await mcp.call_tool(app["url"], app["token"], tool, arguments)


# ------------------------------------------------------------------ which app a request is about
_DO = r"\b(?:send|reply|answer|forward|check|read|open|show|find|search|look|get|list|sort|clean|archive|label|manage|organi[sz]e|summari[sz]e|" \
      r"upload|post|publish|share|schedule|book|add|create|make|generate|render|produce|update|change|edit|delete|remove|move|save|draft|download|export|any|what'?s|do i have|" \
      r"connect|reconnect|set up|enable|switch on|turn on)\b"
_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"\b(?:(?:my|the|new|unread|latest|today'?s) (?:e-?mails?|mails?|inbox)|inbox|gmail|(?:send|forward|reply to|answer|check|read|archive|find|search|label|sort|clean) (?:\w+ ){0,4}(?:e-?mails?|mails?))\b",
     ("gmail", "mail", "inbox", "outlook")),
    (r"\b(?:calendar|meetings?|appointments?|my (?:day|schedule|agenda)|free time)\b", ("calendar", "event")),
    (r"\bwhats? ?app\b|\bwatsapp\b", ("whatsapp",)),
    (r"\b(?:youtube|shorts?|upload (?:\w+ ){0,4}videos?)\b", ("youtube", "video")),
    (r"\b(?:videos?|reels?|clips?|movies?|animations?)\b", ("video", "render", "avatar")),
    (r"\b(?:instagram|facebook|linkedin|tik ?tok|twitter|tweet|threads|social (?:media|post)s?)\b",
     ("instagram", "facebook", "linkedin", "tiktok", "twitter", "social", "post", "channel")),
    (r"\b(?:google drive|my drive|my files on drive)\b", ("drive",)),
    (r"\b(?:spreadsheets?|google sheets?)\b", ("sheet", "airtable")),
    (r"\b(?:slack|discord|telegram|notion|trello|asana|jira|figma|canva|shopify|stripe|dropbox|github|linear|todoist)\b", ()),
)


def covers_everything(app: dict[str, Any]) -> bool:
    """Zapier and Composio reach thousands of apps, but their tools don't name them."""
    names = " ".join([str(app.get("name") or ""), *(str(t.get("name") or "") for t in app.get("tools") or [])]).lower()
    return "zapier" in names or "composio" in names


def about(text: str, apps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The connected apps this request wants used, best first. Empty when it is just a question."""
    low = text.lower()
    if not apps or not re.search(_DO, low):
        return []
    found: list[tuple[int, dict[str, Any]]] = []
    for app in apps:
        tools = " ".join(str(t.get("name") or "") for t in app["tools"]).lower()
        name = app["name"].lower()
        score = 5 if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low) else 0
        for pattern, words in _TOPICS:
            hit = re.search(pattern, low)
            if hit:
                wanted = words or (re.sub(r"\s", "", hit.group(0)),)
                score += 3 if any(w in name for w in wanted) else 2 if any(w in tools for w in wanted) else 0
                if not score and "render" not in words and covers_everything(app):
                    score = 1  # after an app made for it; making a video is not something they do
        if score:
            found.append((score, app))
    found.sort(key=lambda x: -x[0])
    return [a for _, a in found]


# "yes", "connect it", "send it to her too": means nothing alone, so it belongs to the app the last answer used.
_GOES_ON = re.compile(r"(?:yes|yeah|yep|yup|ok|okay|sure|please|go (?:ahead|on)|do (?:it|that|so)|try|again|retry|continue|next|done|ready|connected|"
                      r"allow(?:ed)?|connect|reconnect|enable|switch|turn|i(?:'ve| have)? (?:just )?(?:did|done|connected|allowed|signed|added)|"
                      r"(?:it(?:'s| is)|gmail is|that's) (?:now )?(?:connected|done|ready)|the (?:first|second|third|last|other|next) one)\b")
_POINTS = re.compile(r"\b(?:it|that|this|them|those|these|him|her|one|ones|all|both|first|second|third|last|more|others?)\b")
_ENDS = re.compile(r"(?:(?:ok(?:ay)?|no|nope|nah|great|cool|nice|perfect|good|thanks?|thank you|thx|got it|stop|cancel|never ?mind|bye|very much|so much|"
                   r"it worked|that's all)[\s,.!]*)+")


def goes_on(text: str) -> bool:
    """A short message that continues what an app was just doing."""
    low = re.sub(r"\s+", " ", text.lower().replace("\u2019", "'")).strip()
    if not low or len(low) > 200 or _ENDS.fullmatch(low) or re.match(r"no\b|don't\b|stop\b", low):
        return False
    return bool(_GOES_ON.match(low) or (re.search(_DO, low) and _POINTS.search(low)))


def used_in(meta: Any) -> set[str]:
    """The apps (their slugs) an earlier answer used, from what was saved with it."""
    if isinstance(meta, list):
        return {slug for v in meta for slug in used_in(v)}
    if not isinstance(meta, dict):
        return set()
    if meta.get("tool") == "app" and isinstance(meta.get("input"), dict):
        return {str(meta["input"].get("tool") or "").partition(".")[0]} - {""}
    return {slug for v in meta.values() for slug in used_in(v)}


_MISSING = (
    (_TOPICS[0][0], "email", "Gmail or Zapier"), (_TOPICS[1][0], "a calendar", "Google Calendar"),
    (_TOPICS[2][0], "WhatsApp", "Zapier or Composio (WhatsApp Business), or connect their computer in Settings, so you can use WhatsApp there"),
    (r"\b(?:upload|post|publish) (?:\w+ ){0,6}(?:youtube|instagram|facebook|linkedin|tik ?tok|twitter|threads)\b", "social posting", "Zapier or Buffer"),
)


def missing_for(text: str) -> str:
    """Asked to do something in an app that isn't connected: what the answer should say instead of pretending."""
    low = text.lower()
    if len(low) > 600 or not re.search(_DO, low) or re.search(r"\b(?:how (?:do|can|to)|what is|why)\b", low):
        return ""
    for pattern, what, which in _MISSING:
        if re.search(pattern, low):
            return (f"<app_status>The user may be asking you to act in {what}. No app for that is connected, so you can't read, send or post "
                    f"anything there. If that is what they want, say so in one sentence and tell them to open Plugins, Apps and connect {which}. "
                    "Then help with what you can do now, such as writing the text. Ignore this when they only want something written or explained.</app_status>")
    return ""


def pick_tools(apps: list[dict[str, Any]], text: str, limit: int = 30) -> set[tuple[str, str]]:
    """The tools worth describing in full for this request; the others are listed by name only."""
    every = [(a, t) for a in apps for t in a["tools"]]
    if len(every) <= limit:
        return {(a["slug"], t["name"]) for a, t in every}
    wanted = {w for w in re.findall(r"[a-z]{3,}", text.lower())}
    first = {a["slug"]: len(apps) - i for i, a in enumerate(about(text, apps))}
    reach = {a["slug"] for a in apps if covers_everything(a)}

    def score(pair: tuple[dict[str, Any], dict[str, Any]]) -> int:
        app, tool = pair
        name, desc = _parts(tool["name"]), set(re.findall(r"[a-z]{3,}", str(tool.get("description") or "").lower()))
        return 6 * len(name & wanted) + 2 * len(desc & wanted) + 3 * first.get(app["slug"], 0) + (1 if reads_only(tool) else 0) \
            + (50 if app["slug"] in reach and name & {"action", "actions", "connections"} else 0)  # nothing works there without these

    every.sort(key=score, reverse=True)
    return {(a["slug"], t["name"]) for a, t in every[:limit]}
