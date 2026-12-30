"""Exact answers to small questions language models get wrong: counting letters and words, and date sums.

Models read text in chunks, not letters, and they do calendar arithmetic from memory, so "how many r's are in
strawberry" or "what day was 15 August 1947" can come out wrong from even a strong one. These are worked out
here in plain Python and handed to the model as a tool result. Conservative: no match means no result.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

_QUOTED = r"""['"‘“`]([^'"’”`\n]{1,400})['"’”`]"""
_LETTER_OF = re.compile(
    r"\bhow (?:many|often)\b[^\n]{0,40}?(?:\bletters?\s+)?['\"‘“]?\b([a-z])\b['\"’”]?(?:['’]?s\b)?(?:\s*\([^)\n]{0,30}\))?"
    r"[^\n]{0,40}?\b(?:in|of)\b\s*(?:the\s+)?(?:word|words|phrase|sentence|string|text|name)?\s*:?\s*(.+)", re.I)
_LENGTH_OF = re.compile(
    rf"\bhow (?:many|long)\b[^\n]{{0,20}}\b(letters?|characters?|words?|vowels?|consonants?)\b[^\n]{{0,30}}?\b(?:in|of|does)\b[^\n]{{0,25}}?{_QUOTED}", re.I)

_MONTHS = {m: i for i, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"), ("july", "jul"),
    ("august", "aug"), ("september", "sept", "sep"), ("october", "oct"), ("november", "nov"), ("december", "dec")), 1) for m in names}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"\b(?:(?P<y1>\d{{4}})-(?P<m1>\d{{1,2}})-(?P<d1>\d{{1,2}})"
    rf"|(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m2>{_MONTH})\.?,?\s+(?P<y2>\d{{4}})"
    rf"|(?P<m3>{_MONTH})\.?\s+(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y3>\d{{4}}))\b", re.I)
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_ASKS_DAY = re.compile(r"\b(what|which) (?:day|weekday)\b|\bday of the week\b", re.I)
_BETWEEN = re.compile(r"\bhow (?:many|long)\b[^\n]{0,30}\b(?:days?|weeks?|between|from)\b|\bdays? between\b", re.I)
_IF_TODAY = re.compile(rf"\b(?:if )?today (?:is|was) (?:a )?({'|'.join(_DAYS)})\b", re.I)
_OFFSET = re.compile(r"\b(\d{1,6})\s+(day|week)s?\s+(from (?:now|today)|later|after|before|ago|earlier|hence)\b|\b(?:in|after) (\d{1,6}) (day|week)s?\b", re.I)


def _subject(rest: str) -> str | None:
    """The text being counted in: quoted, or the last word or short phrase of the question."""
    quoted = re.search(_QUOTED, rest)
    if quoted:
        return quoted.group(1)
    plain = rest.split("\n")[0].strip().rstrip("?!. ").strip()
    plain = re.split(r"[?;]|\.\s|, (?:and|then|please)\b", plain)[0].strip()
    return plain if 0 < len(plain) <= 80 and len(plain.split()) <= 6 else None


def _dates(text: str) -> list[date]:
    out: list[date] = []
    for m in _DATE.finditer(text):
        for i in ("1", "2", "3"):
            if m.group(f"y{i}"):
                month = m.group(f"m{i}").lower()
                try:
                    out.append(date(int(m.group(f"y{i}")), int(month) if month.isdigit() else _MONTHS[month], int(m.group(f"d{i}"))))
                except ValueError:
                    pass
    return out


def _letters(text: str) -> list[str]:
    facts: list[str] = []
    asked = _LETTER_OF.search(text)
    if asked:
        letter, subject = asked.group(1).lower(), _subject(asked.group(2))
        if subject and len(subject) > 1:
            words = [w for w in re.findall(r"[^\W\d_]+", subject) if letter in w.lower()]
            each = ", ".join(f"{w}: {w.lower().count(letter)}" for w in words[:20])
            total = subject.lower().count(letter)
            facts.append(f"The letter '{letter}' appears {total} time{'s' if total != 1 else ''} in \"{subject}\""
                         + (f" ({each})" if len(words) > 1 else "") + ".")
    sized = None if asked else _LENGTH_OF.search(text)
    if sized:
        kind, subject = sized.group(1).lower().rstrip("s"), sized.group(2)
        letters = [c for c in subject.lower() if c.isalpha()]
        count = {"letter": len(letters), "character": len(subject), "word": len(subject.split()),
                 "vowel": sum(c in "aeiou" for c in letters), "consonant": sum(c not in "aeiou" for c in letters)}[kind]
        note = " (spaces included)" if kind == "character" and " " in subject else ""
        facts.append(f'"{subject}" has {count} {kind}{"s" if count != 1 else ""}{note}.')
    return facts


def _calendar(text: str, today: date) -> list[str]:
    facts: list[str] = []
    found = _dates(text)
    offset = _OFFSET.search(text)
    days = 0
    if offset:
        days = int(offset.group(1) or offset.group(4)) * (7 if (offset.group(2) or offset.group(5)).lower() == "week" else 1)
        if (offset.group(3) or "").lower() in ("ago", "before", "earlier"):
            days = -days
    supposed = _IF_TODAY.search(text)
    if supposed and offset:
        day = _DAYS[(_DAYS.index(supposed.group(1).lower()) + days) % 7]
        facts.append(f"If today is {supposed.group(1).title()}, the day {abs(days)} days {'later' if days >= 0 else 'earlier'} is {day.title()}.")
        return facts
    if len(found) >= 2 and _BETWEEN.search(text):
        gap = abs((found[1] - found[0]).days)
        facts.append(f"From {found[0]:%d %B %Y} to {found[1]:%d %B %Y} is {gap} days ({gap // 7} weeks and {gap % 7} days), "
                     "not counting the first day.")
    if found and _ASKS_DAY.search(text):
        facts += [f"{d:%d %B %Y} {'is' if d >= today else 'was'} a {d:%A}." for d in found[:3]]
    if offset and (found or re.search(r"from (?:now|today)|\bago\b|\bin \d", offset.group(0), re.I)):
        start = found[0] if found else today
        try:
            end = start + timedelta(days=days)
        except OverflowError:
            return facts
        facts.append(f"{abs(days)} days {'after' if days >= 0 else 'before'} {start:%d %B %Y} is {end:%A, %d %B %Y}.")
    elif len(found) == 1 and re.search(r"\bhow many (?:days|weeks)\b[^\n]{0,30}\b(?:until|till|since|to|left)\b", text, re.I):
        gap = (found[0] - today).days
        facts.append(f"{found[0]:%d %B %Y} is {abs(gap)} days {'from today' if gap >= 0 else 'ago'} (today is {today:%d %B %Y}).")
    return facts


def facts(text: str, today: date) -> list[str]:
    """Exact statements that settle the counting or calendar part of this message (usually none)."""
    if len(text) > 2_000:
        return []
    return [*_letters(text), *_calendar(text, today)][:4]
