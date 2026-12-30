"""Is this JavaScript whole? Reads the text once and reports a bracket, text or comment that is never closed.

Pure Python on purpose: the engine never starts another program with something a user or a model wrote. It isn't a full
parser. It finds what goes wrong most in generated files: code that was cut off, and brackets that don't match.
"""
from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-z0-9_$\u0080-\uffff]+")
_REGEX = re.compile(r"/(?![*/])(?:[^\\/\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*\])+/[a-z]*")
_BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "instanceof", "yield", "await"}
_CLOSES = {")": "(", "]": "[", "}": "{"}
_CONTROL = {"if", "while", "for", "with"}


def problem(code: str) -> str | None:
    """What is wrong, with its line, or None."""
    stack: list[tuple[str, int, bool]] = []  # (bracket, where it opened, after if/while/for)
    i, n, before = 0, len(code), ""  # before: the last word or sign, to tell a regex from a division
    after_control = False

    def line(at: int) -> int:
        return code.count("\n", 0, at) + 1

    if code.startswith("#!"):
        i = code.find("\n") if "\n" in code else n
    while i < n:
        c = code[i]
        in_template = bool(stack) and stack[-1][0] == "`"
        if in_template:
            if c == "\\":
                i += 2
            elif c == "`":
                stack.pop()
                before, i = "text", i + 1
            elif code.startswith("${", i):
                stack.append(("${", i, False))
                before, i = "", i + 2
            else:
                i += 1
            continue
        if c.isspace():
            i += 1
            continue
        if code.startswith("//", i):
            end = code.find("\n", i)
            i = n if end < 0 else end
            continue
        if code.startswith("/*", i):
            end = code.find("*/", i + 2)
            if end < 0:
                return f"a /* comment is never closed (line {line(i)})"
            i = end + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and code[j] != c:
                if code[j] == "\n":
                    return f"a text in {c} quotes is never closed (line {line(i)})"
                j += 3 if code.startswith("\\\r\n", j) else 2 if code[j] == "\\" else 1
            if j >= n:
                return f"a text in {c} quotes is never closed (line {line(i)})"
            before, i = "text", j + 1
            continue
        if c == "`":
            stack.append(("`", i, False))
            i += 1
            continue
        if c == "/" and (before == "" or before in _BEFORE_REGEX or not (before[-1].isalnum() or before[-1] in "_$)]}'\"") or after_control):
            match = _REGEX.match(code, i)
            if match:
                before, after_control, i = "text", False, match.end()
                continue
        word = _WORD.match(code, i)
        if word:
            before, after_control, i = (word.group(0) if before != "." else "name"), False, word.end()
            continue
        after_control = False
        if c in "([{":
            stack.append((c, i, c == "(" and before in _CONTROL))
        elif c in _CLOSES:
            if not stack:
                return f"there is a {c} too many (line {line(i)})"
            opened, at, control = stack.pop()
            if opened == "${" and c == "}":
                before, i = "", i + 1
                continue
            if opened != _CLOSES[c]:
                return f"the {opened} from line {line(at)} is closed with {c} (line {line(i)})"
            after_control = control
        before, i = c, i + 1
    if stack:
        opened, at, _ = stack[-1]
        return f"the {'template text' if opened == '`' else opened} from line {line(at)} is never closed"
    return None
