"""The agent's tool tags: plain text any model can write (cloud, local or simulated), parsed here.

    <run>npm test</run>
    <write path="src/app.py">...</write>
    <read path="src/app.py"/>
    <browse url="https://example.com"/>
    <search>query</search>
    <preview port="3000"/>
    <app tool="notion.search">{"query": "roadmap"}</app>   (a tool of an app the user connected)
    <pc do="open" target="https://www.youtube.com"/>        (the user's own computer, through Lumisk Link)
    <pc do="run" cwd="C:/Users/me/code">npm test</pc>
    <schedule every="day" at="09:00">Summarise my unread email</schedule>
    <handover>Sign in to Uplika in the window that's open.</handover>   (the user's turn: sign-in, codes, payment)

and two that are not actions: <tell>a short line said out loud while it works</tell>, and, for longer work,
its plan: <plan> with one line per step, then <done step="1"/> as each one is finished.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

MAX_TOOLS_PER_STEP = 12
MAX_PLAN = 10

_ATTR = r"""\s*=\s*["']([^"'\n]+)["']"""
TOOL_TAG = re.compile(
    r"<run>(?P<run>[\s\S]*?)</run>"
    rf"|<write\s+path{_ATTR}\s*>(?P<wbody>[\s\S]*?)</write>"
    rf"|<read\s+path{_ATTR}\s*/?>(?:\s*</read>)?"
    rf"|<browse\s+url{_ATTR}\s*/?>(?:\s*</browse>)?"
    r"|<search>(?P<search>[\s\S]*?)</search>"
    rf"|<preview\s+port{_ATTR}\s*/?>(?:\s*</preview>)?"
    rf"|<app\s+tool{_ATTR}\s*>(?P<abody>[\s\S]*?)</app>"
    r"|<pc\b(?P<pcself>[^>]*?)/>"
    r"|<pc\b(?P<pcattrs>[^>]*)>(?P<pcbody>[\s\S]*?)</pc>"
    r"|<schedule\b(?P<sattrs>[^>]*)>(?P<sbody>[\s\S]*?)</schedule>"
    r"|<handover>(?P<hbody>[\s\S]*?)</handover>",
    re.I,
)
# Group numbers of the attribute captures, in the order they appear above.
_WPATH, _RPATH, _URL, _PORT, _APP = 2, 4, 5, 7, 8
_FENCE = re.compile(r"^\s*```[\w+-]*\n([\s\S]*?)\n?```\s*$")


@dataclass
class ToolCall:
    tool: str  # run | write | read | browse | search | preview | app | pc | schedule | handover
    arg: str  # the command, path, url, query or port (for pc: the action)
    body: str = ""  # a file's content (write), app arguments, or a pc action's text
    attrs: dict[str, str] = field(default_factory=dict)  # pc: path, target, cwd, x, y...

    def public(self) -> dict:
        if self.tool == "pc":
            return pc_public(self)
        if self.tool == "handover":
            return {"text": self.body[:500]}
        if self.tool == "schedule":
            return {"when": " ".join(v for v in (self.attrs.get("every"), self.attrs.get("day"), self.attrs.get("at")) if v)[:80],
                    "text": self.body[:500]}
        key = {"run": "command", "write": "path", "read": "path", "browse": "url", "search": "query", "preview": "port",
               "app": "tool"}[self.tool]
        out: dict = {key: self.arg}
        if self.tool == "write":
            out["bytes"] = len(self.body.encode())
        if self.tool == "app":
            out["arguments"] = self.body[:500]
        return out


def _file_body(raw: str) -> str:
    """A file as the model wrote it, without the line break after the tag or a ``` fence around it."""
    body = raw[1:] if raw.startswith("\n") else raw
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1)
    return body if body.endswith("\n") or not body else body + "\n"


_TOOLS = "run|write|read|browse|search|preview|app|pc"
# Some models (gpt-oss) slip into their own call format: "<|channel|>commentary to=pc do=...<|call|>".
_OWN_CALL = re.compile(rf"(?:<\|start\|>\s*\w*\s*)?(?:<\|channel\|>\s*\w+\s*)?\bto=(?:functions\.|tools?\.)?(?P<tool>{_TOOLS})\b"
                       r"(?P<rest>[\s\S]*?)(?:<\|call\|>|<\|end\|>|<\|return\|>|(?=<\|start\|>)|$)", re.I)
_PRIVATE = re.compile(r"<\|channel\|>\s*analysis\s*<\|message\|>[\s\S]*?(?:<\|end\|>|(?=<\|start\|>)|$)", re.I)


def _own_call(match: re.Match[str]) -> str:
    """That call, written as our tag."""
    tool, rest = match.group("tool").lower(), match.group("rest")
    head, found, body = rest.partition("<|message|>")
    head = re.sub(r"<\|constrain\|>\s*\w*", "", head).strip()
    if not found:
        head = re.sub(r"<\|constrain\|>\s*\w*", "", rest).strip()
        return f"<{tool} {head}" if ">" in head else f"<{tool} {head}/>"
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        text = body.strip()
        if re.match(rf"<(?:{_TOOLS})\b", text, re.I):
            return text
        return f"<{tool} {head}>{text}</{tool}>" if head else f"<{tool}>{text}</{tool}>"
    inner = next((str(data.pop(k)) for k in ("text", "content", "body", "command", "cmd", "query", "code") if isinstance(data.get(k), str)), "")
    if tool == "app":
        name = data.pop("tool", None) or data.pop("name", "")
        args = data.get("arguments") if isinstance(data.get("arguments"), dict) else data
        return f'<app tool="{name}">{json.dumps(args)}</app>'
    if "action" in data and "do" not in data:
        data["do"] = data.pop("action")
    attrs = " ".join(f"{k}='{v}'" if '"' in str(v) else f'{k}="{v}"' for k, v in data.items() if isinstance(v, (str, int, float)))
    return f"<{tool} {attrs}>{inner}</{tool}>" if inner or tool in ("run", "search") else f"<{tool} {attrs}/>"


# <app tool="x.y" />, <app tool="x.y" {app: "gmail"} /> and <app tool="x.y" app="gmail"/>: a call without a closing tag.
# What stands inside another action (a file being written, a message to send) is left alone.
_SHORT_APP = re.compile(rf"<(write|run|pc|schedule|app)\b[^>]*(?<!/)>[\s\S]*?</\1>|<app\s+tool{_ATTR}(?P<given>[^<>]*?)/>", re.I)


def _short_app(match: re.Match[str]) -> str:
    """That call, written in full. Arguments that can't be read leave it as it is, so the model is asked to write it again."""
    if match.group("given") is None:
        return match.group(0)
    given = match.group("given").strip()
    if given.startswith("{"):
        try:
            data = json.loads(re.sub(r"([{,]\s*)([A-Za-z_]\w*)\s*:", r'\1"\2":', given))
        except ValueError:
            return match.group(0)
    else:
        data = {k: a or b for k, a, b in _ATTR_PAIR.findall(given)}
        if given and not data:
            return match.group(0)
    return f'<app tool="{match.group(2)}">{json.dumps(data)}</app>'


def tidy(text: str) -> str:
    """A model's reply with its own call format turned into our tags and its control marks removed."""
    text = _SHORT_APP.sub(_short_app, text)
    if "<|" not in text and not re.search(rf"^\s*(?:assistant|commentary)?\s*to=(?:functions\.)?(?:{_TOOLS})\b", text, re.I | re.M):
        return text
    text = _OWN_CALL.sub(_own_call, _PRIVATE.sub("", text))
    text = re.sub(r"<\|start\|>\s*\w*|<\|channel\|>\s*\w*|<\|constrain\|>\s*\w*|<\|[a-z_]{2,20}\|>", "", text)
    return text.strip()


_PLAN = re.compile(r"<plan>([\s\S]*?)</plan>", re.I)
_TELL = re.compile(r"<tell>([\s\S]*?)</tell>", re.I)
MAX_TELLS = 2  # lines said out loud per step


def tells(text: str) -> list[str]:
    """What it wants to say out loud while it works ("We'll use Uplika for this."): short, plain lines."""
    found = [" ".join(re.sub(r"<[^>]*>|[*_`#]", "", t).split())[:200] for t in _TELL.findall(tidy(text))]
    return [t for t in found if t][:MAX_TELLS]
_DONE = re.compile(r"""<done\s+step\s*=\s*["']?(\d{1,2})["']?\s*/?>(?:\s*</done>)?|<done>\s*(\d{1,2})\s*</done>""", re.I)


def plan_of(text: str) -> tuple[list[str], list[int]]:
    """(the steps of a plan in this reply, the numbers of the steps it says are finished)."""
    steps: list[str] = []
    found = _PLAN.search(text)
    if found:
        for line in found.group(1).splitlines():
            step = re.sub(r"^\s*(?:(?:[-*•]|\d{1,2}[.):]|\[[ xX]?\])\s+)+", "", line).strip()
            step = re.sub(r"<[^>]*>|\*\*", "", step).strip()
            if step:
                steps.append(step[:160])
    return steps[:MAX_PLAN], [int(a or b) for a, b in _DONE.findall(text)]


def cut_off(text: str) -> str | None:
    """The opening tag of an action that never ended (the reply hit its length limit)."""
    rest = TOOL_TAG.sub("", text)
    match = re.search(r"<(?:write|run|app|pc|schedule|handover)\b[^>]*(?<!/)>", rest, re.I)
    return match.group(0)[:200] if match else None


def count(text: str) -> int:
    return sum(1 for _ in TOOL_TAG.finditer(text))


def parse(text: str) -> tuple[str, list[ToolCall]]:
    """(the narration without tags, the tool calls in order)."""
    text = tidy(text)
    calls: list[ToolCall] = []
    for match in TOOL_TAG.finditer(text):
        if match.group("run") is not None:
            command = match.group("run").strip()
            if command:
                calls.append(ToolCall("run", command))
        elif match.group(_WPATH) is not None:
            calls.append(ToolCall("write", match.group(_WPATH).strip(), _file_body(match.group("wbody") or "")))
        elif match.group(_RPATH) is not None:
            calls.append(ToolCall("read", match.group(_RPATH).strip()))
        elif match.group(_URL) is not None:
            calls.append(ToolCall("browse", match.group(_URL).strip()))
        elif match.group("search") is not None:
            query = " ".join(match.group("search").split())
            if query:
                calls.append(ToolCall("search", query[:300]))
        elif match.group(_PORT) is not None:
            port = match.group(_PORT).strip()
            if port.isdigit() and 1 <= int(port) <= 65535:
                calls.append(ToolCall("preview", port))
        elif match.group(_APP) is not None:
            body = (match.group("abody") or "").strip()
            fenced = _FENCE.match(body)
            calls.append(ToolCall("app", match.group(_APP).strip()[:120], (fenced.group(1) if fenced else body).strip()))
        elif match.group("pcself") is not None or match.group("pcattrs") is not None:
            attrs = _attrs(match.group("pcself") if match.group("pcself") is not None else match.group("pcattrs"))
            action, packed = _pc_action((attrs.pop("do", "") or attrs.pop("action", "")).strip())
            attrs = {**packed, **attrs}
            raw = match.group("pcbody") or ""
            body = _file_body(raw) if action == "write" else raw.strip()
            if action:
                calls.append(ToolCall("pc", action[:20], body, attrs))
        elif match.group("sattrs") is not None and (match.group("sbody") or "").strip():
            attrs = {k: v[:60] for k, v in _pairs(match.group("sattrs")).items() if k in ("every", "at", "day", "name", "date")}
            calls.append(ToolCall("schedule", attrs.get("every", ""), match.group("sbody").strip()[:4_000], attrs))
        elif (match.group("hbody") or "").strip():
            calls.append(ToolCall("handover", "", " ".join(re.sub(r"<[^>]*>", "", match.group("hbody")).split())[:600]))
    narration = _TELL.sub(lambda m: m.group(1), _DONE.sub("", _PLAN.sub("", TOOL_TAG.sub("", text))))
    opened = cut_off(text)
    if opened:
        narration = narration[:narration.find(opened)]  # half a file is not something to say
    narration = re.sub(r"```[\w+-]*\s*```", "", narration)  # fences emptied by removed tags
    narration = re.sub(r"\n{3,}", "\n\n", narration).strip()
    return narration, calls[:MAX_TOOLS_PER_STEP]


def strip_partial(text: str) -> str:
    """For live display: hide complete tags and a tag still being written at the end."""
    shown = _TELL.sub(lambda m: m.group(1), _DONE.sub("", _PLAN.sub("", TOOL_TAG.sub("", tidy(text)))))
    shown = re.sub(r"</?tell>", "", shown, flags=re.I)
    return re.sub(r"<(run|write|read|browse|search|preview|app|pc|schedule|handover|plan|done)\b[\s\S]*$", "", shown, flags=re.I).rstrip()


_ATTR_PAIR = re.compile(r"""([A-Za-z_][\w-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
# Everything else a model writes in a tag is dropped, so it can never say "sure" for the owner.
PC_ATTRS = ("path", "target", "cwd", "from", "to", "x", "y", "button", "double", "title", "device", "on", "enter", "window",
            "find", "pages", "seconds")
# (tap: on="what it looks like", found in a screenshot when the window doesn't list it)


# do="focus title=Claude", do="open notepad": smaller models put everything in one attribute.
_PACKED = re.compile(rf"\b({'|'.join(PC_ATTRS)})\s*=\s*(.*?)(?=\s+(?:{'|'.join(PC_ATTRS)})\s*=|$)", re.I | re.S)
_MAIN_ATTR = {"open": "target", "press": "on", "focus": "title", "list": "path", "read": "path", "scroll": "to"}


def _pc_action(written: str) -> tuple[str, dict[str, str]]:
    """The action's name, and what stood behind it in the same attribute. Anything unclear stays as written, and is refused."""
    name, _, rest = written.partition(" ")
    name, rest = name.lower(), rest.strip()
    if not rest:
        return name, {}
    found = {k.lower(): v.strip().strip("\"'")[:1_000] for k, v in _PACKED.findall(rest)}
    if found and _PACKED.match(rest):
        return name, found
    if name in _MAIN_ATTR and "=" not in rest:
        return name, {_MAIN_ATTR[name]: rest.strip("\"'")[:1_000]}
    return written.lower(), {}


def _attrs(text: str) -> dict[str, str]:
    return _pairs(text)


def _pairs(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, double, single in _ATTR_PAIR.findall(text or ""):
        out[name.lower()] = (double if double or not single else single)[:1_000]
    return out


def pc_public(call: ToolCall) -> dict:
    """What the UI shows for an action on the user's computer (never the whole file being written)."""
    out: dict = {"action": call.arg}
    out.update({k: v[:400] for k, v in call.attrs.items() if k in PC_ATTRS})
    if call.arg == "run":
        out["command"] = call.body[:2_000]
    elif call.arg in ("type", "fill"):
        out["text"] = call.body[:300]
    elif call.arg == "keys":
        out["keys"] = call.body[:80]
    elif call.arg == "write":
        out["bytes"] = len(call.body.encode())
    return out