"""Helpers for generated websites: extract, repair, review and package."""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone
from html import unescape

_FENCE = re.compile(r"```html[^\n]*\n([\s\S]*?)(?:```|$)", re.I)
_DOC = re.compile(r"<!DOCTYPE html[\s\S]*?(?:</html>|$)", re.I)


def extract_html(text: str) -> str | None:
    """The HTML file from a model reply (fenced block, or a bare document)."""
    match = _FENCE.search(text)
    if match and "<" in match.group(1):
        return match.group(1).strip()
    match = _DOC.search(text)
    return match.group(0).strip() if match else None


def finalize_html(html: str) -> tuple[str, list[str]]:
    """Make a possibly truncated file renderable. Returns (html, fixes applied)."""
    fixes: list[str] = []
    out = html.strip()
    if not out.lower().startswith("<!doctype"):
        out = "<!DOCTYPE html>\n" + out
        fixes.append("added doctype")
    if "<meta name=\"viewport\"" not in out.lower() and "<head>" in out.lower():
        out = re.sub(r"<head>", '<head>\n<meta name="viewport" content="width=device-width, initial-scale=1">', out, count=1, flags=re.I)
        fixes.append("added mobile viewport")
    lowered = out.lower()
    if lowered.count("<style") > lowered.count("</style>"):
        out += "\n</style>"
        fixes.append("closed an unfinished <style>")
    if lowered.count("<script") > lowered.count("</script>"):
        out += "\n</script>"
        fixes.append("closed an unfinished <script>")
    if "</body>" not in out.lower():
        out += "\n</body>"
        fixes.append("closed <body>")
    if "</html>" not in out.lower():
        out += "\n</html>"
        fixes.append("closed <html>")
    return out, fixes


# ------------------------------------------------------------------ changing a page without writing it all again
_EDIT = re.compile(r"^<{5,9} ?FIND[^\n]*\n([\s\S]*?)\n={5,9}[^\n]*\n([\s\S]*?)\n?>{5,9} ?END", re.M)
_SECTION = re.compile(r"<section\b[^>]*\bid\s*=\s*[\"']([\w-]+)[\"'][^>]*>(?:(?!<section\b)[\s\S])*?</section>", re.I)
_MAY_GO = re.compile(r"\b(?:remov\w*|delet\w*|drop|without|get rid|take (?:out|off|away)|replac\w*|only|just (?:one|a|the)|simpl\w*|short\w*|"
                     r"small\w*|minimal\w*|fewer|less|redesign\w*|rebuild|from scratch|start over|different|merg\w*|combin\w*|one page)\b", re.I)


def apply_edits(html: str, reply: str) -> tuple[str, int, int]:
    """(the page with the reply's edits made, how many were made, how many didn't fit). An edit has to fit exactly one
    place; differences in spacing are forgiven."""
    done = failed = 0
    for m in _EDIT.finditer(reply.replace("\r\n", "\n")):
        find, new = m.group(1), m.group(2)
        if not find.strip():
            failed += 1
            continue
        if html.count(find) == 1:
            at, end = html.index(find), html.index(find) + len(find)
        else:
            near = list(re.finditer(r"\s+".join(map(re.escape, find.split())), html)) if html.count(find) == 0 else []
            if len(near) != 1:
                failed += 1
                continue
            at, end = near[0].span()
            new = new.strip("\n")
        html = html[:at] + new + html[end:]
        done += 1
    return html, done, failed


def keep_sections(before: str, after: str, request: str) -> tuple[str, list[str]]:
    """A model that writes the whole page again sometimes leaves sections out. Those nobody asked to remove come back,
    after the same section as before. Returns (page, the names of the sections put back)."""
    if _MAY_GO.search(request):
        return after, []
    back: list[str] = []
    last = ""
    for m in _SECTION.finditer(before):
        name = m.group(1)
        if not re.search(rf"\bid\s*=\s*[\"']{re.escape(name)}[\"']", after):
            spots = {s.group(1): s for s in _SECTION.finditer(after)}
            if last in spots:
                at = spots[last].end()
            elif spots:
                at = next(iter(spots.values())).start()
            else:
                return after, back  # built differently now: there's no safe place for it
            after = after[:at] + "\n\n" + m.group(0) + after[at:]
            back.append(name)
        last = name
    return after, back


_ID_REFS = re.compile(
    r"""getElementById\(\s*['"]([\w-]+)['"]\s*\)|querySelector(?:All)?\(\s*['"]#([\w-]+)['"]\s*\)|\$\(\s*['"]#([\w-]+)['"]\s*\)"""
)
_ID_DEFS = re.compile(r"""\bid\s*=\s*\\?['"]([\w-]+)|\bid\s*:\s*['"]([\w-]+)['"]|\.id\s*=\s*['"]([\w-]+)['"]""")


def missing_elements(html: str) -> list[str]:
    """Element ids the script looks up that the page never has: the script throws and the app shows nothing."""
    defined = {next(g for g in m.groups() if g) for m in _ID_DEFS.finditer(html)}
    wanted: list[str] = []
    for m in _ID_REFS.finditer(html):
        name = next(g for g in m.groups() if g)
        if name not in defined and name not in wanted:
            wanted.append(name)
    return wanted


# The one script source builds may load: three.js for 3D, pinned to one version on jsDelivr.
THREE_VERSION = "0.170.0"
THREE_CDN = f"https://cdn.jsdelivr.net/npm/three@{THREE_VERSION}/"

_SCRIPTS = re.compile(r"<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", re.I)
_DECLARED = re.compile(r"\b(?:const|let|var|function\*?|class)\s+([A-Za-z_$][\w$]*)")
_DESTRUCTURED = re.compile(r"\b(?:const|let|var)\s*[{\[]([^}\]=]*)[}\]]\s*=")
_PARAMS = re.compile(r"\(([^()]*)\)\s*(?:=>|\{)")  # parameters of functions, arrows and methods (and catch)
_ARROW_PARAM = re.compile(r"([A-Za-z_$][\w$]*)\s*=>")
_IMPORTS = re.compile(r"\bimport\s+([\w$*{},\s]+?)\s+from\s*[\"']")  # module scripts (three.js): hoisted names
_WINDOW_PROP = re.compile(r"\b(?:window|globalThis|self)\.([A-Za-z_$][\w$]*)\s*=(?!=)")
_OBJECT_USE = re.compile(r"(?m)^[ \t]*([A-Za-z_$][\w$]*)\.[\w$]+(?:\.[\w$]+)*\s*=(?!=)")
_TOP_USE = re.compile(r"(?m)^([A-Za-z_$][\w$]*)\.[\w$]+(?:\.[\w$]+)*\s*(?:=(?!=)|\()")
_HANDLER_USE = re.compile(r"""\son[a-z]+\s*=\s*["']\s*([A-Za-z_$][\w$]*)\s*[.(]""", re.I)
_BUILTINS = {
    "window", "document", "globalThis", "self", "console", "Object", "Array", "JSON", "Math", "Date", "Number",
    "String", "Boolean", "Promise", "navigator", "localStorage", "sessionStorage", "location", "history", "screen",
    "Notification", "Intl", "CSS", "Element", "HTMLElement", "Node", "Event", "URL", "Symbol", "Reflect", "Map", "Set",
    "this", "event", "alert", "confirm", "prompt", "setTimeout", "clearTimeout", "setInterval", "clearInterval",
    "requestAnimationFrame", "fetch", "structuredClone", "crypto", "performance", "matchMedia", "Audio", "Image",
}


def undefined_objects(html: str) -> list[str]:
    """Objects the page's own script (or an onclick=...) uses but never creates, e.g. `app.save = ...` with no
    `const app`. The script throws a ReferenceError at that line and everything after it never runs."""
    code = "\n".join(_SCRIPTS.findall(html))
    if not code.strip():
        return []
    known = set(_BUILTINS)
    known.update(_DECLARED.findall(code))
    known.update(_WINDOW_PROP.findall(code))
    for group in [*_DESTRUCTURED.findall(code), *_PARAMS.findall(code)]:
        known.update(re.findall(r"[A-Za-z_$][\w$]*", group))  # over-including only makes the check quieter
    known.update(_ARROW_PARAM.findall(code))
    imported = {name for clause in _IMPORTS.findall(code) for name in re.findall(r"[A-Za-z_$][\w$]*", clause)}
    known.update(imported)
    known.update(next(g for g in m.groups() if g) for m in _ID_DEFS.finditer(html))  # id="app" makes window.app
    used: list[str] = []
    for name in [*_OBJECT_USE.findall(code), *_HANDLER_USE.findall(html)]:
        if name not in known and name not in used:
            used.append(name)
    # Top-level code runs in order: `app.x = 1` on an unindented line before `window.app = {...}` or `const app`
    # further down throws too. Function declarations are hoisted, so those may come later.
    ids = {next(g for g in m.groups() if g) for m in _ID_DEFS.finditer(html)}
    for m in _TOP_USE.finditer(code):
        name = m.group(1)
        if name in _BUILTINS or name in ids or name in used or name in imported:
            continue
        if re.search(rf"\bfunction\*?\s+{re.escape(name)}\b", code):
            continue
        made = re.search(rf"\b(?:const|let|var|class)\s+{re.escape(name)}\b|\b(?:window|globalThis|self)\.{re.escape(name)}\s*=(?!=)", code)
        if made and made.start() > m.start():
            used.append(name)
    return used


def app_problems(html: str) -> list[str]:
    """Mistakes that leave a generated app blank or dead, found without running anything."""
    problems = []
    missing = missing_elements(html)
    if missing:
        problems.append("the script looks up " + ", ".join("#" + m for m in missing[:8])
                        + ", but no element in the page has that id")
    undefined = undefined_objects(html)
    if undefined:
        problems.append("the script uses " + ", ".join(f"`{u}`" for u in undefined[:5])
                        + " before or without creating it (a ReferenceError, so the rest of the script never runs)")
    return problems


def static_review(html: str) -> list[str]:
    """Cheap structural checks that run on every build."""
    issues: list[str] = []
    lowered = html.lower()
    if "<title>" not in lowered:
        issues.append("missing <title>")
    if re.search(r"lorem ipsum", lowered):
        issues.append("contains placeholder text (lorem ipsum)")
    external = [s for s in re.findall(r"<script[^>]+src=[\"']([^\"']+)", html, re.I)
                if not s.startswith("data:") and not s.startswith(THREE_CDN)]
    if external:
        issues.append("loads external scripts: " + ", ".join(external[:3]))
    if re.search(r"<img(?![^>]*\balt=)[^>]*>", html, re.I):
        issues.append("an image is missing alt text")
    if len(html) < 800:
        issues.append("page looks too short")
    issues.extend(app_problems(html))
    return issues


def site_title(html: str, fallback: str = "Website") -> str:
    match = re.search(r"<title>([\s\S]*?)</title>", html, re.I)
    title = unescape(match.group(1)).strip() if match else ""
    return (title or fallback)[:80]


def zip_site(html: str, title: str) -> bytes:
    buffer = io.BytesIO()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    readme = (
        f"# {title}\n\nGenerated {stamp}.\n\nOpen `index.html` in a browser, or upload the folder to any static host "
        "(Netlify, Vercel, GitHub Pages, Cloudflare Pages).\n"
    )
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("index.html", html)
        archive.writestr("README.md", readme)
    return buffer.getvalue()


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "website"
