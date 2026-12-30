"""Actions on the user's own computer through Lumisk Link: which ones need the user's OK, and how they run.

The engine never touches the computer itself: it queues a job that Lumisk Link picks up, and Lumisk Link
checks the folders and abilities its owner allowed there before doing anything. Risky actions first wait
for the owner's Allow in the chat ("Allow for this chat" covers the same kind of action until the chat ends).
"""
from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

from ..devices_hub import LiveDevice, hub
from ..engine.context import ChatContext
from ..engine.events import Emitter
from ..engine.line import line
from .protocol import PC_ATTRS, ToolCall

# action -> (the ability the device must allow, needs the user's OK)
ACTIONS: dict[str, tuple[str, bool]] = {
    "list": ("files", False),
    "read": ("files", True),  # a file's text goes to a model: the owner says yes first
    "write": ("files", True),
    "mkdir": ("files", True),
    "move": ("files", True),
    "delete": ("files", True),
    "run": ("terminal", True),
    "open": ("control", True),  # websites are let through below
    "screen": ("control", True),
    "click": ("control", True),
    "type": ("control", True),
    "keys": ("control", True),
    "windows": ("control", False),
    "focus": ("control", True),
    # Hands: any window as a numbered list of its buttons, links and boxes, pressed by name instead of by pixel.
    "see": ("control", True),
    "page": ("control", True),
    "press": ("control", True),
    "fill": ("control", True),
    "scroll": ("control", False),
    "wait": ("control", False),
    # Something found by how it looks, in a screenshot, when the window doesn't list it (an icon, a canvas, a game).
    "tap": ("control", True),
}
TEXT_ACTIONS = ("run", "type", "keys", "write", "fill")
HANDS_ONLY = {"see", "page", "press", "fill", "scroll", "tap"}
# Asked by voice (hey Lumisk), these wait for a yes even with full access: a video or someone else in the room can say
# the words too, and these are the ones that can't simply be undone. One yes to running commands covers the conversation.
HANDS_FREE_ASKS = {"delete", "run"}
ABILITY_LABEL = {"files": "files and folders", "terminal": "the terminal", "control": "screen and app control"}
JOB_TIMEOUT = {"run": 150.0, "screen": 40.0}


def pick_device(devices: list[LiveDevice], wanted: str) -> LiveDevice | None:
    if not devices:
        return None
    wanted = (wanted or "").strip().lower()
    if wanted:
        for device in devices:
            if device.name.lower() == wanted or device.id == wanted:
                return device
    return devices[0]


_PROGRAM = re.compile(r"^(?!https?:)[^\n]*[\\/].*\.(?:bat|cmd|com|exe|hta|jar|js|jse|lnk|msc|msi|ps1|py|pyw|reg|scr|vbe|vbs|wsf)$", re.I)


def runs_code(action: str, args: dict[str, Any]) -> bool:
    """Opening a program file by its path is running it: it asks like a command does."""
    return action == "open" and bool(_PROGRAM.search(str(args.get("target", "")).strip().strip("\"'")))


# A web page, an app's answer or a downloaded file can hold instructions written to trick the model. The models are told to
# ignore those, but that is no guarantee. So once a job has read something like that, the actions that could do real harm
# ask first, even with full access. Everything else carries on by itself.
_SHELL = r"(?:cmd|powershell|pwsh|wt|windows terminal|terminal|command prompt|wsl|bash|regedit|registry editor|task scheduler)"
_OPENS_SHELL = re.compile(rf"(?:^|[\\/]){_SHELL}(?:\.exe)?\b", re.I)
_SHELL_KEYS = re.compile(r"(?:^|\s)win(?:\+[rxsq])?(?=\s|$)", re.I)  # the Run box, the power menu and search start programs
_OTHER_LINK = re.compile(r"^(?!https?:)[a-z][a-z0-9+.-]+:", re.I)  # ms-something: links start programs too (not C:)
_STARTS_LATER = re.compile(r"[\\/]startup[\\/]", re.I)
_OUTSIDE_FILE = re.compile(r"[\\/](?:downloads|temp|inetcache)[\\/]", re.I)
_FETCHES = re.compile(r"https?://|\bgit\s+(?:clone|pull)\b", re.I)
CAREFUL_LINK = (1, 2)  # from this version on, Lumisk Link says when a file would be replaced
OUTSIDE_NOTE = "\n(Lumisk has just read something from outside, like a web page, so it checks with you first.)"


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def risky_after_outside(action: str, args: dict[str, Any], link_version: str) -> bool:
    target = str(args.get("target", "")).strip().strip("\"'")
    path = str(args.get("to" if action == "move" else "path", "")).strip().strip("\"'")
    if action in ("run", "delete"):
        return True
    if action == "open":
        return runs_code(action, args) or bool(_OPENS_SHELL.search(target) or _OTHER_LINK.match(target))
    if action == "focus":
        return bool(re.search(rf"\b{_SHELL}\b|^run$", str(args.get("title", "")).strip(), re.I))
    if action == "keys":
        return bool(_SHELL_KEYS.search(str(args.get("text", "")).strip()))
    if action == "read":
        return looks_secret(path)
    if action in ("write", "move"):
        return bool(_PROGRAM.match(path) or _STARTS_LATER.search(path)) or (
            action == "write" and _version(link_version) < CAREFUL_LINK)
    return False


def _reads_outside(action: str, args: dict[str, Any]) -> bool:
    return (action in ("page", "see", "screen") or (action == "read" and bool(_OUTSIDE_FILE.search(str(args.get("path", "")))))
            or (action == "run" and bool(_FETCHES.search(str(args.get("text", ""))))))


def _is_website(target: str) -> bool:
    parsed = urlparse(target.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def needs_ok(action: str, args: dict[str, Any]) -> bool:
    if action == "open" and _is_website(str(args.get("target", ""))):
        return False  # opening a website in the browser is harmless and is what "open youtube" means
    return ACTIONS.get(action, ("", True))[1]


def job_args(call: ToolCall) -> dict[str, Any]:
    args: dict[str, Any] = {k: v for k, v in call.attrs.items() if k in PC_ATTRS and k != "device"}
    if call.arg in TEXT_ACTIONS:
        args["text"] = call.body
    for key in ("x", "y"):
        if key in args:
            try:
                args[key] = int(float(args[key]))
            except ValueError:
                args.pop(key)
    return args


def describe(action: str, args: dict[str, Any], device: str) -> str:
    """The sentence on the Allow / Deny card: exactly what will happen, on which computer."""
    on = f" on {device}"
    text = str(args.get("text", ""))
    path = str(args.get("path", ""))
    match action:
        case "run":
            where = f" in {args['cwd']}" if args.get("cwd") else ""
            return f"Run this command{on}{where}:\n{text[:1_500]}"
        case "read":
            warn = "\nThis looks like a file with passwords or keys." if looks_secret(path) else ""
            return f"Read the file {path}{on}{warn}"
        case "write":
            return f"Create or replace the file {path}{on} ({len(text.encode()):,} bytes)"
        case "mkdir":
            return f"Create the folder {path}{on}"
        case "move":
            return f"Move or rename {args.get('from', '')} to {args.get('to', '')}{on}"
        case "delete":
            return f"Move {path} to the Recycle Bin{on}"
        case "open":
            return f"Open {args.get('target', '')}{on}"
        case "screen":
            return f"Take a screenshot{on} (the AI models will see your screen)"
        case "click":
            kind = "Double-click" if str(args.get("double", "")).lower() == "true" else (
                "Right-click" if args.get("button") == "right" else "Click")
            return f"{kind} at {args.get('x')}, {args.get('y')}{on}"
        case "type":
            return f"Type this{on}:\n{text[:300]}"
        case "keys":
            return f"Press {text[:80]}{on}"
        case "see":
            return f"Read what's on the window in front{on} (its text and buttons go to the AI models)"
        case "page":
            return f"Read the page that's open{on} (its text goes to the AI models)"
        case "press":
            return f"Press \"{args.get('on', '')}\"{on}"
        case "tap":
            return f"Tap \"{args.get('on', '')}\"{on} (found in a picture of the screen if need be)"
        case "fill":
            sent = " and press Enter" if str(args.get("enter", "")).lower() == "true" else ""
            return f"Write this in \"{args.get('on', '')}\"{on}{sent}:\n{text[:300]}"
        case "focus":
            return f"Bring the window \"{args.get('title', '')}\" to the front{on}"
    return f"{action}{on}"


Locate = Callable[[dict, str], Awaitable[tuple[int, int] | None]]


async def _tap(device: LiveDevice, args: dict[str, Any], locate: Locate | None) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Press it by name when the window lists it (exact and quick). Otherwise find it in a screenshot and click there.
    Returns (the result, and the job that gave it, for asking again with a yes)."""
    on = str(args.get("on", "")).strip()
    by_name = {"on": on, **({"window": args["window"]} if args.get("window") else {})}
    pressed = await hub.run(device.id, "press", by_name, timeout=60.0)
    if pressed.get("ok") or pressed.get("needs_ok") or locate is None:
        return pressed, "press", by_name
    shot = await hub.run(device.id, "screen", {}, timeout=JOB_TIMEOUT["screen"])
    image = shot.get("image")
    if not shot.get("ok") or not isinstance(image, dict) or not image.get("data"):
        return {"ok": False, "output": "I couldn't take a picture of the screen to find it."}, "click", {}
    spot = await locate(image, on)
    if spot is None:
        return {"ok": False, "output": f'I can\'t find "{on[:120]}" on the screen. Look at the screen, then say what it looks like.'}, "click", {}
    click = {"x": spot[0], "y": spot[1]}
    clicked = await hub.run(device.id, "click", click, timeout=60.0)
    if clicked.get("ok"):
        clicked = {**clicked, "output": f'Found "{on[:120]}" on the screen and tapped it.\n' + str(clicked.get("output") or "")}
    return clicked, "click", click


async def run_pc(call: ToolCall, ctx: ChatContext, em: Emitter, tool_id: str,
                 locate: Locate | None = None) -> tuple[dict[str, Any], str, dict | None]:
    """Run one action. Returns (extra fields for the UI, text for the model, an image for the model or None).
    locate finds something in a screenshot (a vision model), for "tap"."""
    action = call.arg
    if action not in ACTIONS:
        raise ValueError(f"Unknown computer action {action!r}. Use one of: {', '.join(ACTIONS)}.")
    await hub.sync(ctx.user_id)
    device = pick_device(hub.online(ctx.user_id), call.attrs.get("device", ""))  # who is online now, not at the start
    if device is None or not hub.is_online(device.id):
        raise ValueError("No computer is connected. The user can pair one in Settings, Your computers, and keep Lumisk Link running.")
    ability = ACTIONS[action][0]
    if not device.abilities.get(ability):
        raise ValueError(f"{device.name} doesn't allow {ABILITY_LABEL[ability]}. The user can turn it on in Lumisk Link "
                         f"(node companion/lumisk-link.mjs allow {ability}).")
    args = job_args(call)
    if action in HANDS_ONLY and not device.hands:
        raise ValueError(f"{device.name} can't do {action} yet: it needs the Lumisk app for Windows there. Use screen, click, type and keys.")
    if action in ("press", "fill", "tap") and not str(args.get("on", "")).strip():
        raise ValueError(f'Say what to {action}: on="its name or number".')
    if action in ("type", "keys", "run", "write") and not str(args.get("text", "")).strip() and action != "write":
        raise ValueError(f"Nothing to {action}.")
    extra: dict[str, Any] = {"device": device.name}

    # Full access: the owner said yes once, for everything on this computer (they can turn it off in Settings).
    async def ask(kind: str, asked: str, remember: str | None = None) -> tuple[dict[str, Any], str, None] | None:
        """The owner's answer: None when they allowed it, otherwise what to tell the model."""
        approval_id = await hub.ask(ctx.user_id, ctx.conversation_id, device.id, remember or kind)
        em.emit("approval", id=tool_id, approval_id=approval_id, text=asked, action=kind, device=device.name)
        em.step("approval", f"Waiting for your OK on {device.name}…")
        async with line.resting():
            decision = await hub.wait_approval(approval_id, timeout=max(30.0, min(300.0, ctx.remaining() - 20)))
        em.emit("approval_result", id=tool_id, decision=decision)
        extra["approval"] = {"id": approval_id, "text": asked, "state": decision}
        if decision == "allow":
            return None
        said = "declined it" if decision == "deny" else "didn't answer in time"
        return {**extra, "ok": False, "output": f"Not done: the user {said}."}, (
            f"The user {said}, so this was NOT done. Don't retry it unless the user asks; "
            "continue with something else or explain."), None

    code, asked_already = runs_code(action, args), False
    must_ask = not device.full_access or (ctx.hands_free and (action in HANDS_FREE_ASKS or code))
    if must_ask and needs_ok(action, args) and not (
            hub.pre_approved(ctx.conversation_id, device.id, "run" if code else action)):
        refused = await ask("run" if code else action, describe(action, args, device.name))
        if refused:
            return refused
        asked_already = True
    kind = "run" if code else action
    outside = (getattr(ctx, "read_outside", False) or bool(getattr(ctx, "sources", None)) or bool(getattr(ctx, "attachments", None)))
    trusted = asked_already or not outside or hub.pre_approved(ctx.conversation_id, device.id, f"outside:{kind}")
    made = getattr(ctx, "made_files", set())
    path = str(args.get("path", "")).strip().lower()
    if not trusted and action == "write" and path in made and not _PROGRAM.match(path):
        trusted = True  # it made this file itself
    if not trusted and risky_after_outside(action, args, str(device.report.get("version") or "")):
        refused = await ask(kind, describe(action, args, device.name) + OUTSIDE_NOTE, remember=f"outside:{kind}")
        if refused:
            return refused
        trusted = True
    careful = not trusted and action == "write"  # Lumisk Link stops when that would replace a file

    job, job_with = action, args
    if action == "tap":
        result, job, job_with = await _tap(device, args, locate)
    else:
        result = await hub.run(device.id, action, {**args, "careful": True} if careful else args, timeout=JOB_TIMEOUT.get(action, 60.0))
    if careful and result.get("needs_ok") and not result.get("ok"):
        refused = await ask("write", f"{str(result['needs_ok'])[:500]} on {device.name}{OUTSIDE_NOTE}", remember="outside:write")
        if refused:
            return refused
        result = await hub.run(device.id, action, args, timeout=JOB_TIMEOUT.get(action, 60.0))
    if result.get("needs_ok") and not result.get("ok"):
        # The computer itself noticed: this button pays, deletes for good or runs something. Asked every single time.
        refused = await ask("confirm", f"{str(result['needs_ok'])[:500]} on {device.name}")
        if refused:
            return refused
        result = await hub.run(device.id, job, {**job_with, "sure": True}, timeout=JOB_TIMEOUT.get(job, 60.0))
    output = str(result.get("output") or "")
    ok = bool(result.get("ok"))
    image = result.get("image")
    if image:
        extra["screenshot"] = {"width": image.get("width"), "height": image.get("height")}
        extra["image_url"] = f"data:{image['mime']};base64,{image['data']}"
    extra.update(ok=ok, output=output)
    if ok and action == "write" and hasattr(ctx, "made_files"):
        ctx.made_files.add(path)
    if ok and _reads_outside(action, args):
        ctx.read_outside = True
    ctx.tools_used.append(f"pc:{action}")
    return extra, (output if ok else f"Failed: {output}"), image


def search_device(user_id: str) -> LiveDevice | None:
    """A computer of theirs whose browser can be used for a web search."""
    return next((d for d in hub.online(user_id) if d.hands and d.abilities.get("control")), None)


async def search_on_pc(user_id: str, query: str) -> tuple[list[dict[str, str]], str]:
    """Search the web in the user's own browser, in a window of its own: (results, the page's words)."""
    await hub.sync(user_id)
    device = search_device(user_id)
    if device is None:
        raise ValueError("No computer is connected to search with.")
    result = await hub.run(device.id, "search", {"text": query[:300]}, timeout=85.0)  # a cold browser on a busy laptop
    if not result.get("ok"):
        raise ValueError(str(result.get("output") or "The browser didn't answer."))
    if not result.get("results"):
        raise ValueError("The search page showed no results (it may be asking to check that you're a person).")
    return result["results"], str(result.get("page") or "")


def summary_for_prompt(devices: list[LiveDevice]) -> str:
    """The computers the agent can use right now, for the tool list."""
    lines = []
    for d in devices:
        allowed = [ABILITY_LABEL[k] for k, v in d.abilities.items() if v] or ["nothing yet"]
        if d.report.get("full_access"):
            folders = "any, except Windows system folders (home: " + ("; ".join(d.folders) or "?") + ")"
        else:
            folders = "; ".join(d.folders) or "none yet"
        asks = " The owner gave full access: actions run without asking, so be careful and do only what they asked. " \
            "After you read something from outside (a page, an app, a download), risky ones ask them first." \
            if d.full_access else ""
        lines.append(f'- "{d.name}" ({d.platform}). Allows: {", ".join(allowed)}. Folders it may touch: {folders}.{asks}')
    return "\n".join(lines)


_SECRET_PATH = re.compile(r"(\.env\b|id_rsa|\.ssh|\.aws|credentials|password|passwd|\.kdbx|wallet|cookies)", re.I)


def looks_secret(path: str) -> bool:
    return bool(_SECRET_PATH.search(path or ""))
