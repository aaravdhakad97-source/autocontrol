"""Before the agent may say "done": are the files it wrote whole, valid and connected to each other?

Nothing the agent wrote is ever executed here, and no other program is started. Python is parsed with `ast`, JSON with
`json`, and JavaScript is read by `jscan`, which finds cut-off code and brackets that don't match. What is found goes back to the model, which fixes it and tries again.
"""
from __future__ import annotations

import ast
import asyncio
import json
import re
from html import unescape

from ..engine import site
from . import jscan

MAX_BYTES = 400_000
MAKES = re.compile(r"\b(build|create|make|write|code|develop|generate|add|design|set up)\b", re.I)
FILE_NAME = re.compile(r"(?<![\w/\\.@-])([\w-]{1,60}\.(?:html?|css|jsx?|tsx?|mjs|py|json|md|txt|sql|java|cs|cpp|c|go|rs|rb|php|sh|ps1|ya?ml))\b", re.I)
NOT_FILES = {"node.js", "next.js", "vue.js", "react.js", "three.js", "express.js", "d3.js", "chart.js", "p5.js", "nuxt.js",
             "socket.io.js", "jquery.js", "moment.js", "alpine.js", "discord.js", "backbone.js", "ember.js"}
_REF = re.compile(r"""<(?:script|link|a|img|source|iframe|video|audio)\b[^>]*?\b(?:src|href)\s*=\s*["']([^"'#?]+)""", re.I)
_LEFT_OUT = re.compile(
    r"(?:#|//|/\*|<!--)[^\n]{0,40}(?:\brest of (?:the |your )?(?:code|file|page|script|styles?)\b|\bexisting code\b|\bremains? (?:the )?(?:same|unchanged)\b|"
    r"\bsame as (?:before|above)\b|\b(?:add|implement|write|put) (?:your|the) (?:own )?(?:code|logic|implementation)(?: goes)? here\b)", re.I)


def norm(path: str) -> str:
    out: list[str] = []
    for part in path.replace("\\", "/").split("/"):
        if part == ".." and out and out[-1] != "..":
            out.pop()
        elif part not in ("", "."):
            out.append(part)
    return "/".join(out).lower()


def _name(path: str) -> str:
    return re.split(r"[\\/]", path)[-1]


def _braces(css: str) -> bool:
    text = re.sub(r"/\*[\s\S]*?\*/|\"[^\"\n]*\"|'[^'\n]*'", "", css)
    return text.count("{") == text.count("}")


def _one(path: str, body: str) -> list[str]:
    """What is wrong inside one file."""
    name, found = _name(path), []
    kind = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if not body.strip():
        return [] if name in ("__init__.py", ".gitkeep") else [f"{name} is empty."]
    left_out = _LEFT_OUT.search(body)
    if left_out:
        found.append(f"{name} has a placeholder instead of the code: \"{left_out.group(0).strip()[:80]}\". Write the whole file.")
    if kind == "py":
        try:
            ast.parse(body)
        except (SyntaxError, ValueError) as exc:
            found.append(f"{name} doesn't parse: {getattr(exc, 'msg', exc)} (line {getattr(exc, 'lineno', '?')}).")
    elif kind == "json" and not name.lower().startswith(("tsconfig", "jsconfig")):
        try:
            json.loads(body)
        except ValueError as exc:
            found.append(f"{name} isn't valid JSON: {str(exc)[:120]}.")
    elif kind in ("js", "mjs", "cjs"):
        jsx = re.search(r"(?:return|=>|=)\s*\(?\s*<[A-Za-z>]", body)
        error = None if jsx else jscan.problem(body)
        if error:
            found.append(f"{name} doesn't parse: {error}.")
    elif kind == "css" and not _braces(body):
        found.append(f"{name} has a {{ or }} missing, so part of the design won't show.")
    elif kind in ("html", "htm"):
        low = body.lower()
        if "<html" in low and "</html>" not in low:
            found.append(f"{name} stops before the end (no </html>). Write the whole file.")
        for m in re.finditer(r"<script\b([^>]*)>([\s\S]*?)</script>", body, re.I):
            attrs, code = m.group(1), m.group(2)
            if "src=" in attrs.lower() or not code.strip() or re.search(r"type\s*=\s*[\"'](?!text/javascript|module|application/javascript)", attrs, re.I):
                continue
            error = jscan.problem(code)
            if error:
                found.append(f"A script in {name} doesn't parse: {error}.")
                break
    return found


def _links(files: dict[str, str], seen: str) -> list[str]:
    """Pages that point at files nobody wrote, and scripts that look for things the page doesn't have."""
    found: list[str] = []
    known = {norm(p): body for p, body in files.items()}
    for path, body in files.items():
        if not re.search(r"\.html?$", path, re.I):
            continue
        folder = norm(path).rsplit("/", 1)[0] if "/" in norm(path) else ""
        scripts = [body]
        missing: list[str] = []
        for m in _REF.finditer(body):
            ref = unescape(m.group(1)).strip()
            if not ref or re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|/|\{|\$|<)", ref, re.I) or "." not in _name(ref):
                continue
            target = norm(f"{folder}/{ref}")
            if target in known:
                if target.endswith((".js", ".mjs")):
                    scripts.append(known[target])
            elif _name(ref).lower() not in seen and ref not in missing:
                missing.append(ref)
        if missing:
            found.append(f"{_name(path)} uses {', '.join(missing[:6])}, which you haven't written.")
        lost = site.missing_elements("\n".join(scripts))
        if lost:
            found.append(f"The script of {_name(path)} looks for elements the page doesn't have: "
                         + ", ".join(f"#{x}" for x in lost[:6]) + ". The id in the page and in the script must be the same.")
    return found


def _check(files: dict[str, str], request: str, seen: str) -> list[str]:
    seen = seen.lower()
    problems: list[str] = []
    if files and MAKES.search(request):
        have = {_name(p).lower() for p in files}
        for name in dict.fromkeys(m.group(1) for m in FILE_NAME.finditer(request)):
            if name.lower() not in have and name.lower() not in NOT_FILES and name.lower() not in seen:
                problems.append(f"The user asked for {name}, and it isn't there yet.")
    for path, body in files.items():
        if len(body) <= MAX_BYTES:
            problems += _one(path, body)
    problems += _links(files, seen)
    return list(dict.fromkeys(problems))[:8]


PAGE = re.compile(r"\.html?\b|\b(?:web ?sites?|web ?pages?|landing pages?|(?:web ?)?apps?|dashboards?|games?|trackers?|calculators?|portfolios?|ui|front.?end)\b", re.I)


def builds_page(request: str) -> bool:
    """Is a page or web app being made? Then the design counts too."""
    return bool(MAKES.search(request) and PAGE.search(request))


def polish(files: dict[str, str]) -> list[str]:
    """What still makes a finished, working page look like a first draft. Empty when it is good enough to show."""
    if not any(re.search(r"\.html?$", p, re.I) for p in files):
        return []
    text = "\n".join(b for p, b in files.items() if re.search(r"\.(?:html?|css|m?js)$", p, re.I))
    css = "\n".join([b for p, b in files.items() if p.lower().endswith(".css")] + re.findall(r"<style[^>]*>([\s\S]*?)</style>", text, re.I))
    if not css or re.search(r"cdn\.tailwindcss|bootstrap(?:\.min)?\.css", text):
        return []
    found: list[str] = []
    if re.search(r"(?<![\w.$])(?:window\.)?(?:prompt|alert|confirm)\s*\(", text):
        found.append("it uses the browser's own pop-ups (prompt, alert or confirm). Edit in place, ask inside the page, and offer undo after deleting")
    if len(re.sub(r"\s+", " ", css)) < 2_600:
        found.append("the styling is bare. Give it a real design: a type scale, generous spacing, depth, a clear main action and states for every control")
    if css.count("var(--") < 4:
        found.append("colours, spacing and radius are not in :root variables, and there is no dark theme (prefers-color-scheme)")
    if ":focus" not in css:
        found.append("there is no visible keyboard focus (:focus-visible)")
    if not re.search(r"\btransition\b|@keyframes", css):
        found.append("nothing moves. Add short transitions for hover, adding, finishing and removing, and respect prefers-reduced-motion")
    if not re.search(r"@media[^{]*width|clamp\(|auto-fi[lt]", css):
        found.append("there is no layout for small screens")
    lists = re.search(r"createElement\(\s*['\"](?:li|tr|article)|innerHTML\s*[+=]|\.map\(", text)
    if lists and not re.search(r"empty|nothing|no (?:\w+ )?(?:tasks?|items?|results?|notes?|entries|data)\b", text, re.I):
        found.append("nothing is shown while there is no content yet. Add a friendly empty state that says what to do first")
    if re.search(r"(?:textContent|innerText)\s*=\s*['\"][^\w'\"\s]{1,3}['\"]|<button[^>]*>\s*[^\w<\s]{1,3}\s*</button>", text) and "aria-label" not in text and "ariaLabel" not in text:
        found.append("buttons that are only a sign have no name (aria-label). Use inline SVG icons with labels")
    return found if len(found) >= 2 else []


async def problems(files: dict[str, str], request: str, seen: str = "") -> list[str]:
    """What still has to be fixed. `files`: path -> text written in this run; `seen`: text of the listings and files it
    looked at, so files that were already there don't count as missing."""
    if not files:
        return []
    return await asyncio.to_thread(_check, dict(files), request, seen)
