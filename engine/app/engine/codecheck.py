"""Static checks on the code inside an answer. Nothing is ever executed.

Python blocks are parsed with `ast`, JSON blocks with `json`. A block that doesn't parse is sent to
a repair model with the parser's error; its fix replaces the block only if the fix parses too.
Snippets that aren't meant to be whole programs are left alone: REPL transcripts (>>>), notebook
magics (%pip, !ls), shell commands labelled as Python, and JSON with comments or "..." in it.
"""
from __future__ import annotations

import ast
import json
import os
import re
import textwrap
import warnings
from dataclasses import dataclass

MAX_CODE_CHARS = 60_000  # bigger blocks aren't worth a repair round trip
MAX_REPAIRS = 3

PYTHON = {"python", "py", "python3", "py3"}
JSON = {"json"}

# A fenced block: ```lang ... ``` (or ~~~). The body excludes the newline before the closing fence.
FENCE = re.compile(
    r"^[ \t]{0,3}(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[^\s`]*)[^\n]*\n(?P<body>.*?)\n?[ \t]{0,3}(?P=fence)[ \t]*$",
    re.S | re.M,
)
_REPL = re.compile(r"^\s*(>>>|\.\.\.)( |$)", re.M)
_NOTEBOOK = re.compile(r"^\s*[%!]\S", re.M)
_SHELL_LINE = re.compile(
    r"^\s*(\$ )?(pip3?|python3?|py|conda|uv|poetry|pipx|npm|npx|yarn|pnpm|cd|export|git|curl|wget|sudo|"
    r"apt(-get)?|brew|choco|winget|docker|kubectl|mkdir|ls|cat|echo|source|set)\b(?!\s*[(=.\[])",
)


@dataclass
class Block:
    start: int  # offsets of the code body inside the answer
    end: int
    lang: str  # "python" | "json"
    code: str
    error: str  # e.g. "line 3: expected ':'"


def language(tag: str) -> str | None:
    tag = tag.lower().strip("{}.")
    return "python" if tag in PYTHON else "json" if tag in JSON else None


def python_error(code: str) -> str | None:
    src = textwrap.dedent(code)
    if not src.strip() or _REPL.search(src) or _NOTEBOOK.search(src):
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. an invalid escape sequence is a warning, not an error
            ast.parse(src)
    except SyntaxError as exc:
        lines = [line for line in src.splitlines() if line.strip()]
        if lines and all(_SHELL_LINE.match(line) for line in lines):
            return None  # shell commands under a python label: harmless, nothing to repair
        where = f"line {exc.lineno}: " if exc.lineno else ""
        return f"{where}{exc.msg}"
    except (ValueError, RecursionError, MemoryError):  # null bytes, absurd nesting: not a normal answer
        return None
    return None


def json_error(code: str) -> str | None:
    src = code.strip()
    if not src or "..." in src or "…" in src or re.search(r"^\s*//|/\*", src, re.M):
        return None  # an abbreviated example or JSON-with-comments: not meant to be strict JSON
    try:
        json.loads(src)
    except json.JSONDecodeError as exc:
        if exc.msg == "Extra data" and _is_json_lines(src):
            return None
        return f"line {exc.lineno}: {exc.msg}"
    except RecursionError:
        return None
    return None


def _is_json_lines(src: str) -> bool:
    try:
        for line in src.splitlines():
            if line.strip():
                json.loads(line)
    except (json.JSONDecodeError, RecursionError):
        return False
    return True


def error_for(lang: str, code: str) -> str | None:
    return python_error(code) if lang == "python" else json_error(code)


def checkable(answer: str) -> int:
    """How many blocks in the answer the checker understands."""
    return sum(1 for m in FENCE.finditer(answer) if language(m.group("lang")) and len(m.group("body")) <= MAX_CODE_CHARS)


def find_broken(answer: str, limit: int = MAX_REPAIRS) -> list[Block]:
    broken: list[Block] = []
    for match in FENCE.finditer(answer):
        lang = language(match.group("lang"))
        code = match.group("body")
        if not lang or len(code) > MAX_CODE_CHARS:
            continue
        error = error_for(lang, code)
        if error:
            broken.append(Block(match.start("body"), match.end("body"), lang, code, error))
            if len(broken) >= limit:
                break
    return broken


def extract_fix(text: str, lang: str) -> str | None:
    """The code from the repair model's reply: the first fenced block in the same (or no) language."""
    for match in FENCE.finditer(text or ""):
        tag = match.group("lang")
        if not tag or language(tag) == lang:
            return match.group("body")
    return None


def accept_fix(block: Block, fixed: str | None) -> str | None:
    """A fix is used only if it parses and is a plausible edit of the original (not a stub or a rewrite)."""
    if not fixed or not fixed.strip():
        return None
    size, original = len(fixed.strip()), len(block.code.strip())
    if size < original * 0.5 or size > original * 3 + 400:
        return None
    if error_for(block.lang, fixed):
        return None
    indent = _common_indent(block.code)
    if indent and _common_indent(fixed) != indent:
        fixed = textwrap.indent(textwrap.dedent(fixed), indent)  # keep the block where it was (e.g. in a list)
    return fixed.rstrip("\n")


def _common_indent(code: str) -> str:
    leads = [re.match(r"[ \t]*", line).group(0) for line in code.splitlines() if line.strip()]  # type: ignore[union-attr]
    return os.path.commonprefix(leads) if leads else ""


def splice(answer: str, fixes: list[tuple[Block, str]]) -> str:
    """Put the fixed code in place of the broken blocks (from the end, so earlier offsets stay valid)."""
    for block, code in sorted(fixes, key=lambda item: item[0].start, reverse=True):
        answer = answer[: block.start] + code + answer[block.end:]
    return answer
