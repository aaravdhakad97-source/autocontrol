"""Intent + difficulty classifier.

Fast, free and deterministic (runs before any model is called, in well under 1 ms):
weighted pattern signals vote for an intent, the margin between the top two intents
gives the confidence, and length/complexity markers give the difficulty.
Explicit choices always win: the mode picked in the UI, or a slash command such as
/website, /code, /image, /research or /compare at the start of the message.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

INTENT_LABEL: dict[str, str] = {
    "chat": "conversation",
    "website_build": "website build",
    "code": "coding",
    "debug": "debugging",
    "image": "image generation",
    "video": "video generation",
    "audio": "audio generation",
    "research": "research",
    "data_analysis": "data analysis",
    "document": "writing",
    "translation": "translation",
    "other": "general",
}

# Slash commands -> UI mode.
SLASH_COMMANDS: dict[str, str] = {
    "/website": "website", "/site": "website", "/web": "website",
    "/code": "code", "/debug": "debug",
    "/image": "image", "/img": "image", "/draw": "image",
    "/research": "research", "/search": "research",
    "/compare": "compare",
    "/write": "document", "/translate": "translation",
    "/agent": "agent", "/terminal": "agent", "/run": "agent",
    "/team": "team",
}
# UI mode -> forced intent.
MODE_INTENT: dict[str, str] = {
    "website": "website_build", "code": "code", "debug": "debug", "image": "image",
    "research": "research", "document": "document", "translation": "translation", "agent": "code",
}


def _p(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


_LANGS = (
    r"english|hindi|spanish|french|german|italian|portuguese|japanese|chinese|mandarin|korean|arabic|russian|"
    r"bengali|bangla|tamil|telugu|marathi|gujarati|punjabi|urdu|kannada|malayalam|turkish|dutch|polish|"
    r"indonesian|vietnamese|thai|swedish|greek|hebrew|persian|ukrainian"
)

# intent -> [(pattern, weight, human-readable signal)]
_SIGNALS: dict[str, list[tuple[re.Pattern[str], float, str]]] = {
    "website_build": [
        (_p(r"\b(build|make|create|design|generate|code|develop|launch|need|want|give me)\b[^.?!\n]{0,48}"
            r"\b(website|web ?site|landing ?page|web ?page|home ?page|portfolio site|site|web ?app|one[- ]pager|microsite)\b"),
         3.2, "asks to build a website"),
        (_p(r"\b(website|landing ?page|web ?page|home ?page)\b"), 1.2, "mentions a website"),
        (_p(r"\b(hero section|navbar|nav bar|footer section|responsive layout|tailwind|html page)\b"), 0.8, "front-end layout terms"),
    ],
    "image": [
        (_p(r"\b(draw|paint|sketch|illustrate|render|generate|create|make|design)\b[^.?!\n]{0,32}"
            r"\b(image|picture|photo|illustration|logo|art(work)?|drawing|painting|wallpaper|poster|icon|avatar|sticker|banner|thumbnail)\b"),
         3.0, "asks for an image"),
        (_p(r"\b(image|picture|photo|illustration|wallpaper|logo|painting|drawing) of\b"), 2.2, "describes an image"),
    ],
    "video": [
        (_p(r"\b(generate|create|make|render|produce|animate)\b[^.?!\n]{0,32}\b(video|animation|clip|reel|movie|short film)\b"),
         3.0, "asks for a video"),
    ],
    "audio": [
        (_p(r"\b(generate|create|make|compose|produce|record|sing)\b[^.?!\n]{0,32}"
            r"\b(song|music|track|voice ?over|audio|podcast|jingle|beat|melody)\b|\btext[- ]to[- ]speech\b"),
         3.0, "asks for audio"),
    ],
    "debug": [
        (_p(r"(traceback|stack ?trace|exception|segfault|syntaxerror|typeerror|referenceerror|valueerror|keyerror|"
            r"attributeerror|indexerror|nullpointer|undefined is not|cannot read propert|is not defined|module ?not ?found|"
            r"importerror|compil(e|ation) error|build (fails|failed|error)|exit code [1-9]|errno|panic:)"),
         2.6, "includes error output"),
        (_p(r"\b(bug|error|crash(es|ing)?|broken|not working|doesn'?t work|isn'?t working|fails?|failing|wrong output|"
            r"throws|freez(es|ing))\b"), 1.2, "something is broken"),
        (_p(r"\b(fix|debug|troubleshoot|why (does|is|am|do)|what'?s wrong)\b"), 0.9, "asks for a fix"),
    ],
    "code": [
        (_p(r"```|(^|\n)\s*(def |function |class |import |from \w+ import|const |let |public static|#include|package main|SELECT .+ FROM)"),
         1.6, "contains code"),
        (_p(r"\b(write|create|implement|build|generate|refactor|optimi[sz]e|convert|port|code)\b[^.?!\n]{0,48}"
            r"\b(function|script|class|program|code|api|endpoint|regex|query|algorithm|component|hook|cli|bot|"
            r"module|unit tests?|test suite|backend|server|parser|scraper|extension)\b"), 2.6, "asks for code"),
        (_p(r"\b(python|javascript|typescript|java|c\+\+|c#|golang|rust|kotlin|swift|php|ruby|sql|bash|powershell|"
            r"react|next\.?js|node(\.?js)?|django|flask|fastapi|express|vue|angular|svelte|pandas|numpy|pytorch)\b"),
         1.1, "names a language or framework"),
        (_p(r"\b(algorithm|recursion|big[- ]o|data structure|leetcode|endpoint|schema|docker|kubernetes|git)\b"),
         0.8, "programming topic"),
    ],
    "research": [
        (_p(r"\b(research|sources?|citations?|cite|references|literature review|studies|evidence|peer[- ]reviewed|fact[- ]check)\b"),
         1.8, "asks for sources"),
        (_p(r"\b(latest|recent|current(ly)?|today|this (week|month|year)|news|trending|2025|2026|price of|market (size|share))\b"),
         1.4, "needs current information"),
        (_p(r"\b(compare|comparison|vs\.?|versus|pros and cons|which is better|best \w+( \w+)? for)\b"), 0.8, "comparison question"),
    ],
    "data_analysis": [
        (_p(r"\b(csv|dataset|data ?set|spreadsheet|excel|xlsx|dataframe|pivot|regression|correlation|statistic(s|al)|"
            r"median|standard deviation|forecast|kpis?|cohort|a/b test)\b"), 1.8, "works with data"),
        (_p(r"\b(analy[sz]e|analysis|chart|plot|graph|visuali[sz]e|insights?)\b"), 0.9, "asks for analysis"),
    ],
    "document": [
        (_p(r"\b(write|draft|compose|create|prepare|give me)\b[^.?!\n]{0,32}\b(essay|email|e-mail|letter|blog( post)?|"
            r"article|report|cover letter|resume|cv|proposal|story|poem|speech|caption|bio|newsletter|press release|"
            r"outline|summary|description|post|tweet|thread|lyrics|slogan|tagline|agenda|plan)\b"), 2.6, "asks for writing"),
        (_p(r"\b(summari[sz]e|rewrite|rephrase|paraphrase|proofread|polish|edit (this|my)|tl;?dr|"
            r"make (this|it) (shorter|longer|formal|casual|friendlier))\b"), 2.0, "edits text"),
    ],
    "translation": [
        (_p(r"\b(translate|translation|translator)\b"), 3.0, "asks to translate"),
        (_p(rf"\b(in|into|to) ({_LANGS})\b"), 1.0, "names a target language"),
    ],
}

_HARD = _p(
    r"\b(complex|complete|full[- ]?stack|production|scalable|enterprise|architecture|distributed|security|"
    r"optimi[sz](e|ation)|performance|concurren\w+|multi[- ]?(page|step|tenant|thread\w*)|end[- ]to[- ]end|"
    r"detailed|in[- ]depth|comprehensive|advanced|rigorous|prove|proof|derive|e-?commerce|dashboard|"
    r"authentication|payments?|real[- ]time|machine learning|from scratch|step[- ]by[- ]step|think (hard|carefully))\b"
)
# Short questions that still need careful working: a quick, low-effort answer is where these go wrong.
_WORKING = _p(
    r"\b(probability|chances? of|remainder|divisible|prime|factorial|integers?|digits?|permutations?|combinations?|"
    r"how many (ways|times|numbers|integers|different|possible|trailing)|percent(age)?|ratio|average speed|"
    r"km/?h|mph|simplify|equations?|derivative|integral|theorem|puzzle|riddle|logic|knights?|knaves?|"
    r"always (tell|lie)s?|exact (fraction|value|number|output)|what (exactly )?(does|will) this .{0,30}(print|output|return)|"
    r"catch(es)? up|in (how many|what order)|original price|discount|interest|profit|loss)\b|\d\s*%"
)
_GREETING = _p(
    r"^\s*(hi|hii+|hello|hey|heya|yo|sup|thanks|thank you|thx|ok(ay)?|cool|nice|great|good (morning|afternoon|evening|night)|"
    r"how are you|what'?s up|namaste|hola)\b[\s!.?]*\S{0,20}\s*$"
)


@dataclass
class Classification:
    intent: str
    difficulty: str
    confidence: float
    method: str  # heuristic | explicit
    signals: list[str] = field(default_factory=list)
    mode: str = "auto"

    @property
    def label(self) -> str:
        return INTENT_LABEL.get(self.intent, self.intent)

    def public(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "label": self.label,
            "difficulty": self.difficulty,
            "confidence": round(self.confidence, 2),
            "method": self.method,
            "signals": self.signals[:4],
        }


def parse_slash(message: str) -> tuple[str | None, str]:
    """'/code write a parser' -> ('code', 'write a parser')."""
    match = re.match(r"^\s*(/[a-z]+)(?![\w-])\s*", message, re.I)  # "/code-review" is a skill, not /code
    if not match:
        return None, message
    mode = SLASH_COMMANDS.get(match.group(1).lower())
    if mode is None:
        return None, message
    return mode, message[match.end():].strip()


def score_intents(text: str) -> tuple[dict[str, float], dict[str, list[str]]]:
    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}
    for intent, signals in _SIGNALS.items():
        for pattern, weight, label in signals:
            if pattern.search(text):
                scores[intent] = scores.get(intent, 0.0) + weight
                reasons.setdefault(intent, []).append(label)
    return scores, reasons


NEEDS_WORKING = "needs working out"
# An exact length is counted, not guessed; records and rankings are where small models repeat old or wrong facts.
_EXACT_LENGTH = _p(r"\b(exactly|precisely)\s+(\d+|two|three|four|five|six|seven|eight|nine|ten|twelve|twenty)\s+(words?|characters?|letters?|syllables?|sentences?)\b")
_RECORD = _p(
    r"\b(which|who|what)\b.{0,60}\b(the (most|fewest|largest|biggest|smallest|longest|shortest|tallest|highest|deepest|fastest|"
    r"oldest|youngest|richest|heaviest|closest|farthest|first)|world record)\b"
)


def estimate_difficulty(text: str, intent: str, attachments_chars: int = 0) -> tuple[str, list[str]]:
    signals: list[str] = []
    stripped = text.strip()
    if _GREETING.match(stripped):
        return "easy", ["short greeting"]
    points = 0
    length = len(stripped) + attachments_chars
    if length > 1_500:
        points += 2
        signals.append("long request")
    elif length > 400:
        points += 1
        signals.append("detailed request")
    hard_terms = {m.group(0).lower() for m in _HARD.finditer(stripped)}
    if hard_terms:
        points += min(3, len(hard_terms))
        signals.append("complexity: " + ", ".join(sorted(hard_terms)[:3]))
    working = intent in ("chat", "other", "data_analysis", "research") and bool(re.search(r"\d", stripped)) and bool(_WORKING.search(stripped))
    if working:
        points += 1
        signals.append(NEEDS_WORKING)
    elif _EXACT_LENGTH.search(stripped):
        points += 1
        signals.append("exact length")
    elif intent in ("chat", "other", "research") and _RECORD.search(stripped):
        points += 1
        signals.append("record or ranking")
    requirements = len(re.findall(r"(^|\n)\s*([-*•]|\d+[.)])\s+", stripped))
    if requirements >= 3:
        points += 1
        signals.append(f"{requirements} listed requirements")
    code_lines = stripped.count("\n") if "```" in stripped else 0
    if code_lines > 60:
        points += 1
        signals.append("large code sample")

    if intent == "website_build":
        return ("hard" if points >= 2 else "medium"), signals
    if points >= 3:
        return "hard", signals
    if points == 0 and length < 140 and intent in ("chat", "translation", "other", "document"):
        return "easy", signals or ["short, simple request"]
    if points == 0 and length < 60:
        return "easy", signals or ["short request"]
    return "medium", signals


# "Build a fitness app", "make me a habit tracker": the user wants the working thing, built and shown, which the
# website builder does (one self-contained web app with a live preview). Named non-web stacks stay a code answer.
_BUILD_APP = _p(
    r"\b(build|make|create|design|generate|develop|code|need|want|give me|show me)\b[^.?!\n]{0,48}"
    r"\b(apps?(?!\s+(ideas?|names?|stores?|suggestions?|recommendations?|developers?|development company))|application|dashboard|tracker|planner|to-?do list|game|calculator|timer|stopwatch|quiz|converter|"
    r"organi[sz]er|journal|budget(ing)? tool)\b"
)
_NOT_WEB = _p(
    r"\b(python|flask|django|fastapi|java|kotlin|swift(ui)?|flutter|dart|react native|android studio|xcode|c\+\+|c#|"
    r"\.net|rust|golang|pygame|unity|godot|roblox|lua|cli|command[- ]line|desktop app|backend|server|rest api|"
    r"(discord|telegram|whatsapp|slack) bot|chrome extension|browser extension|script)\b"
)
_NO_CODE = _p(r"\b(don'?t|do not|dont|no|without|not)\b[^.?!\n]{0,24}\bcode\b")
# "How do I make an app?" asks for guidance, not for the app.
_HOW_TO = _p(r"\bhow (do|can|could|would|should|much|long)\b|\bhow to\b|\bsteps to\b|\bwhat (do i need|does it take|language|framework)\b|\bideas? for\b")


# Hinglish and Hindi put the verb last: "ek website banao", "cricket ka game bana do", "website बना दो".
_MADE = (r"(?:\b(?:bana|bna)(?:o|do|dena|iye|dijiye|na|ni)?\b(?!ye|te)|बना(?:ओ|ना|नी|इए|\s|$))")
_SITE_WORD = r"(?:website|web ?site|landing ?page|web ?page|home ?page|webapp|site|वेबसाइट)"
_MAKE_SITE_HI = _p(rf"{_SITE_WORD}[^.?!\n]{{0,60}}{_MADE}")
_MAKE_APP_HI = _p(rf"\b(?:apps?|application|dashboard|tracker|planner|game|calculator|timer|quiz)\b[^.?!\n]{{0,60}}{_MADE}")
# Asking about it, not for it: "how do I make a website?", "website kaise banaye", "ideas for an app".
_ABOUT_IT = _p(
    r"^\W*(?:(?:so|ok|okay|hey|hi|please|and|but)\W+)*(?:how(?! about)|what(?:'?s)?(?! i (?:want|need))|why|which|when|where|who|is|are|does|did|"
    r"should|suggest|recommend|explain|compare)\b"
    r"|\b(?:know|learn|explain|tell me|show me|teach me|guide me|wondering|understand)\b[^.?!\n]{0,20}\b(?:how|what|why)\b"
    r"|\bideas? for\b|\bsteps to\b|\bkaise\b|\bkya (?:hai|hota|hoti)\b|कैसे|क्या (?:है|होता|होती)")
# Their own site, somewhere else: "make my website faster" is advice, not a new site.
_THEIR_SITE = _p(rf"\b(?:make|get)\s+(?:my|our|this|the)\s+(?:\w+\s+)?{_SITE_WORD}\s+(?:\w+er|look|load|work|rank|more|mobile|responsive|secure)\b")
# "A website for my bakery", said without a verb.
_JUST_NAMED = re.compile(rf"\W*(?!(?:my|our|the|this|that|your|his|her|their)\b)(?:[\w-]+\s+){{0,3}}{_SITE_WORD}(?:\s+(?:for|about|with|like)\b[^.?!\n]*)?\W*", re.I)


def asks_for_site(text: str) -> bool:
    """Wants a website made. Only talking about one ("my website is slow", "what is a landing page?") is a question like any other."""
    if _ABOUT_IT.search(text) or _THEIR_SITE.search(text):
        return False
    return bool(_SIGNALS["website_build"][0][0].search(text) or _MAKE_SITE_HI.search(text) or _JUST_NAMED.fullmatch(text)
                or re.search(r"\b(?:hero section|navbar|nav bar|footer section|html page)\b", text, re.I)
                and re.search(r"\b(?:build|make|create|design|code|generate)\b", text, re.I))


_OFTEN_MISTYPED = ("build", "make", "create", "design", "website", "portfolio", "application", "banao")
_REAL_WORDS = frozenset("built guild resign crate male lake take cake bake wake fake sake makes maker website".split())


@lru_cache(maxsize=2048)
def _spelled(word: str) -> str:
    low = word.lower()
    if low in _FILLER or low in _REAL_WORDS or low.startswith(_OFTEN_MISTYPED):
        return word
    return next((w for w in _OFTEN_MISTYPED if abs(len(low) - len(w)) <= 1 and SequenceMatcher(None, low, w).ratio() >= 0.8), word)


def tidy(text: str) -> str:
    """Typos in the words that decide what kind of request it is ("biuld", "webiste"). Only for reading it: the models get the user's own words."""
    return re.sub(r"[A-Za-z]{4,12}", lambda m: _spelled(m.group(0)), text) if len(text) <= 400 else text


def wants_app(text: str) -> bool:
    """A request for a working app (built and shown), not for code or a marketing page."""
    text = tidy(text)
    if not (_BUILD_APP.search(text) or _MAKE_APP_HI.search(text)) or (_ABOUT_IT.search(text) and not _NO_CODE.search(text)):
        return False
    return not _NOT_WEB.search(text) or bool(_NO_CODE.search(text))


# "Let's build a website" says nothing about the website. What is left of a request without these words is what it says.
_FILLER = frozenset("""
a an the and or of for to in on with by at from is are be this that it its me my mine i im we our us you your please pls plz
let lets can could would will shall want wants need needs like some one new just now ok okay hey hi hello lumisk help start
build make create design generate develop code write give show do get have launch
android ios iphone mobile phone windows web based
website websites web site sites page pages landing home homepage webpage app apps application dashboard game games tool project software
good nice best better great cool awesome amazing beautiful modern simple professional pro premium realistic attractive perfect
clean responsive full complete proper very really super fast quick quickly working real online html css js javascript
ek mujhe mujhko mere mera meri hame hamein humein banao bana banana banado banaao do de dena dedo chahiye karo kar karna hai hain
ho ke ki ka ko liye accha achha acha sa si bhai yaar please zara
मुझे मुझको मेरा मेरी मेरे हमें हमारा हमारी एक बनाओ बना बनाना बनानी बनाकर दो दे दीजिए चाहिए करो है हैं के की का को लिए अच्छा अच्छी सी सा वेबसाइट वेब साइट ऐप एप
portfolio personal business company startup agency blog shop store ecommerce commerce brand dukaan dukan
red blue green orange purple pink teal gold yellow black white gray grey dark light colour color colorful
""".split())
_WORD = re.compile(r"(?:[^\W\d_]|[\u0900-\u097f]){2,}|\d+")
# These name what the app does, so they are enough on their own.
_APP_KIND = _p(r"\b(calculator|timer|stopwatch|to-?do|quiz|converter|journal)\b")
_DECIDE = _p(r"\b(you|u) (can )?(decide|choose|pick)\b|\bup to you\b|\bsurprise me\b|\b(any|random|demo|sample|example|test|whatever)\b|\banything\b|"
             r"\b(tum|aap|khud|apne aap) (hi )?(decide|choose|dekh)\b|\bkuch bhi\b")


def needs_details(text: str) -> bool:
    """A request to build something that doesn't say what: "let's build a website", "make an app". Building it anyway means
    guessing everything. A subject is enough ("a website for my gym", "a habit tracker"); a kind of site is not ("a portfolio website",
    "a site for my business")."""
    if _DECIDE.search(text) or "://" in text:
        return False
    return all(word in _FILLER for word in _WORD.findall(tidy(text).lower())) and not (
        wants_app(text) and _APP_KIND.search(text))


_CALLED_OFF = _p(r"^\W*(never ?mind|cancel|stop|leave it|forget (it|about)|no thanks?|not now|nahi|rehne do|chhodo|chodo)\b")
_ANOTHER_JOB = _p(r"^\W*(please\s+|now\s+)?(open|launch|close|play|take a|translate|draw|summari[sz]e|explain|debug|calculate|solve|"
                  r"write (an?|the) (email|mail|essay|letter|poem|story|function|script|program))\b")
_ASKING_BACK = _p(r"^\W*(what|which|how|why|who|when|where|suggest|recommend|hi+|hello|hey)\b")


def answers_questions(text: str) -> str:
    """Lumisk asked what to build and this came back: "answer" (build it), "question" (still open) or "other" (not about it)."""
    if _CALLED_OFF.search(text) or _ANOTHER_JOB.search(text):
        return "other"
    if not _DECIDE.search(text) and _ASKING_BACK.search(text) and (text.rstrip().endswith("?") or len(text) < 40):
        return "question"
    return "answer"


_PARTS = re.compile(r"[,;\n]|[.!?]+(?=\s)|\b(?:and|also|then|plus|but|aur)\b", re.I)


def several_parts(text: str) -> bool:
    """Several things asked in one message: the easiest place to miss one."""
    return len(text) > 60 and sum(1 for part in _PARTS.split(text) if len(part.split()) >= 2) >= 4


# Things to do ON the user's own computer. Only used when a computer is paired and online (Lumisk Link).
_APPS = (r"youtube|google|gmail|chrome|edge|firefox|brave|spotify|notepad|calculator|calc|file explorer|explorer|"
         r"settings|control panel|task manager|vs ?code|visual studio code|word|excel|powerpoint|outlook|teams|"
         r"whatsapp|discord|telegram|steam|netflix|instagram|facebook|twitter|x\.com|linkedin|github|camera|photos|"
         r"paint|terminal|powershell|command prompt|cmd|music|maps|calendar|clock|store")
_COMPUTER = _p(
    rf"\b(open|launch|start|run|close|quit|play|show me)\b\s+(up\s+)?(the\s+|my\s+)?(microsoft\s+|ms\s+|google\s+|apple\s+)?"
    rf"({_APPS})\b"
    r"|\b(on|in|from|to) (my|this|the) (pc|computer|laptop|desktop|machine|system|screen)\b"
    r"|\bmy (documents|downloads|desktop|pictures|photos|music|videos)( folder)?\b"
    r"|\b(create|make|add|rename|delete|remove|move|copy|organi[sz]e|clean ?up|sort|zip|unzip)\b[^.?!\n]{0,30}"
    r"\b(folders?|files?|directory|directories)\b"
    r"|\b(take|grab) a screenshot\b|\bwhat'?s on my screen\b"
    r"|\b(turn|switch) (on|off) (wi-?fi|bluetooth|dark mode|night light)\b|\b(volume|brightness) (up|down)\b"
    r"|\b(lock|shut ?down|restart|sleep) (my|the) (pc|computer|laptop)\b"
)
_ABOUT_CODE = _p(r"\b(in|with|using) (python|javascript|node|bash|java|c#|go|rust)\b|\bwrite (a|the) (script|function|program|code)\b")


_THREE_D = _p(r"\b3-?d\b|three\.?js|\bwebgl\b|\b(rotating|spinning|floating) (globe|planet|cube|model|object)\b")


def wants_3d(text: str) -> bool:
    """'Add 3D animations', 'a three.js hero', 'a spinning globe': builds may load the pinned three.js."""
    return bool(_THREE_D.search(text))


# Hinglish and Hindi put the verb last: "youtube kholo", "chrome band kar do", "यूट्यूब खोलो".
_DO_HI = (r"(?:\b(?:khol(?:o|na|iye)?|chala(?:o|na)?|chalu|laga(?:o|na)?|bhej(?:o|na)?|dhoon?d(?:h)?(?:o|na)?|hata(?:o|na)?|baja(?:o|na)?|"
          r"band|open|close|start|play|search) (?:do|de|dena|kar|karo|kardo|karna|dijiye)\b|"
          r"\b(?:kholo|chalao|lagao|bhejo|dhoondo|dhundo|hatao|bajao|dikhao)\b|"
          r"खोलो|खोल दो|खोल दे|चलाओ|चला दो|बजाओ|बजा दो|भेजो|भेज दो|ढूंढो|दिखाओ|हटाओ|हटा दो|(?:बंद|चालू|शुरू|ओपन|सर्च) (?:करो|कर दो))")
_APPS_HI = r"यूट्यूब|गूगल|क्रोम|व्हाट्सएप|व्हाट्सऐप|इंस्टाग्राम|फेसबुक|नोटपैड|कैमरा|सेटिंग्स?|कैलकुलेटर"
_COMPUTER_HI = _p(rf"(?:\b(?:{_APPS})\b|{_APPS_HI})[^.?!\n]{{0,25}}?{_DO_HI}")
_PLAY_ON = _p(r"\b(play|watch|put on)\b[^.?!\n]{1,60}\bon (youtube|spotify|netflix)\b")
_QUESTION = _p(r"^\W*(?:(?:and|so|but|ok(?:ay)?|hey|lumisk)\W+)*(?:what|which|who|whom|whose|when|where|why|how|is|are|was|were|does|do|did|"
               r"should|tell me|explain|define|kya|kaun|kab|kahan|kyun?|kaise|kitn[aei])\b")


def wants_computer(text: str) -> bool:
    """'Open YouTube', 'make a folder in my Documents', 'take a screenshot': do it on the user's computer."""
    if _ABOUT_CODE.search(text) or _HOW_TO.search(text):
        return False
    return bool(_COMPUTER.search(text) or ((_COMPUTER_HI.search(text) or _PLAY_ON.search(text)) and not _QUESTION.search(text)))


# Said to the Lumisk app on a computer, an instruction to do something means: do it here.
_ACTION = _p(
    r"^\W*(?:please\s+|now\s+|then\s+|can you\s+|could you\s+|would you\s+|will you\s+|i want you to\s+|go and\s+)*"
    r"(?:open|launch|start|close|quit|click|double[- ]click|right[- ]click|type|press|scroll|select|copy|paste|drag|"
    r"send|reply|message|text|email|call|post|upload|download|install|uninstall|find (?:the|my|a) (?:file|folder)|"
    r"create (?:a |the )?(?:new )?(?:file|folder|note)|save|rename|move|delete|organi[sz]e|fill|book|order|play|pause|"
    r"turn|switch|set|change|connect|disconnect|log ?in|sign ?in|go to|minimi[sz]e|maximi[sz]e|print)\b"
    r"|\b(?:my|the|this) (?:screen|window|app|browser|tab)\b"
)


def wants_action(text: str) -> bool:
    """'Send Riya a WhatsApp message', 'click the blue button': only used for requests spoken to the Lumisk app."""
    return bool(_ACTION.search(text)) and not _ABOUT_CODE.search(text) and not _HOW_TO.search(text)


# The same instructions anywhere in the message ("it's too loud, turn it down"). Not sure enough to act on, but worth reading properly.
_JOB = _p(
    r"^\W*(?:(?:please|now|then|so|ok|okay|yes|yeah|no|well|just|also|and|but|hey|lumisk|can you|could you|would you|will you|let'?s|"
    r"i (?:want|need|told|asked|said)(?: you)?(?: to)?|i'?d like(?: you)? to|go and|go ahead and|try to|you can|you should)\W+)*"
    r"(?:open|launch|start|close|quit|exit|click|double[- ]click|right[- ]click|type|press|scroll|select|copy|paste|drag|send|reply|"
    r"message|text|email|call|post|upload|download|install|uninstall|find|search|look up|look for|google|save|rename|move|delete|remove|"
    r"organi[sz]e|fill|book|order|play|pause|resume|skip|mute|unmute|put on|watch|turn|switch|set|change|connect|disconnect|log ?in|"
    r"sign ?in|go (?:to|back)|minimi[sz]e|maximi[sz]e|print|check my|show me my|continue|do (?:it|that|this|the same))\b")
_CLAUSES = re.compile(r"[.!?,;:\n।]+|\b(?:and|then|so|but|aur|phir)\b", re.I)


def may_be_job(text: str) -> bool:
    """Perhaps something to do on the computer, said in passing. The reading step decides."""
    if _ABOUT_CODE.search(text) or _HOW_TO.search(text) or plain_question(text):
        return False
    return bool(re.search(_DO_HI, text, re.I)) or any(_JOB.search(part) for part in _CLAUSES.split(text) if part.strip())


def plain_question(text: str) -> bool:
    """'What is the capital of France?': answered straight away, there is nothing to work out first."""
    return bool(_QUESTION.search(text)) and len(text.split()) <= 25


_SMALL_TALK = _p(r"^\W*(?:hi+|hello|hey|thanks?(?: you)?|ok(?:ay)?|good (?:morning|afternoon|evening|night)|bye|namaste|shukriya)\b[^.?!]{0,20}[.?!]?\s*$")


def small_talk(text: str) -> bool:
    return bool(_SMALL_TALK.search(text)) and not may_be_job(text)


_PICTURE = _p(r"\b(picture|photo|image|pic|screenshot)s?\b")
_POINTS = _p(r"\b(it|this|that|these|those|here|there|left|right|top|bottom|colou?r|see|look|says?|written)\b")


def about_picture(text: str) -> bool:
    """A spoken follow-up about the picture Lumisk just looked at ("what does it say?"), not a new request."""
    return bool(_PICTURE.search(text)) or (len(text.split()) <= 14 and bool(_POINTS.search(text)) and not may_be_job(text))


_CHAT_APP = _p(r"\bwhat?s? ?app\b|\btelegram\b|\bsignal\b|\bmessenger\b")


def wants_chat_app(text: str) -> bool:
    """'Send Riya a WhatsApp message': typed in a chat, while the user's own computer is connected."""
    return bool(_CHAT_APP.search(text)) and wants_action(text) and not wants_app(text)


_MAKE_IMAGE = _p(
    r"\b(draw|paint|sketch|illustrate|render|generate|create|make|design|turn|redraw|recreate)\b\s+(me\s+)?"
    r"(an?\s+|the\s+|this\s+|it\s+|a\s+new\s+|another\s+|new\s+)?(image|picture|photo|illustration|drawing|painting|"
    r"version|cartoon|art(work)?|logo|poster|wallpaper|avatar|sticker)\b"
    r"|\binto\s+(an?\s+)?(cartoon|anime|painting|drawing|sketch|watercolou?r|illustration|pixel art|3d render)\b"
)


def classify(message: str, mode: str = "auto", attachments: list[dict[str, Any]] | None = None,
             images: int = 0) -> Classification:
    attachments = attachments or []
    att_chars = sum(len(str(a.get("content", ""))) for a in attachments)
    text = message.strip()

    forced = MODE_INTENT.get(mode)
    if forced:
        difficulty, dsignals = estimate_difficulty(text, forced, att_chars)
        return Classification(forced, difficulty, 1.0, "explicit", [f"{mode} mode selected", *dsignals], mode)

    text = tidy(text)
    scores, reasons = score_intents(text)
    app = wants_app(text)
    if not app and scores.get("website_build") and not asks_for_site(text):
        del scores["website_build"]
    elif not app and _MAKE_SITE_HI.search(text):
        scores["website_build"] = scores.get("website_build", 0.0) + 2.0
    if app:
        scores["website_build"] = scores.get("website_build", 0.0) + 3.4
        reasons.setdefault("website_build", []).insert(0, "asks to build an app")
    elif _BUILD_APP.search(text) and _NOT_WEB.search(text) and not _HOW_TO.search(text):
        scores["code"] = scores.get("code", 0.0) + 2.6
        reasons.setdefault("code", []).append("asks for an app in a named stack")
    if _NO_CODE.search(text) and scores.get("website_build"):
        scores["website_build"] += 1.5
        reasons["website_build"].append("wants the result, not code")
    if images and scores.get("image") and not _MAKE_IMAGE.search(text):
        # "Write a caption for this photo" is about the attached image, not a request to paint one.
        scores["image"] -= 2.5
    if any(a.get("kind") == "data" or str(a.get("name", "")).lower().endswith((".csv", ".tsv", ".xlsx", ".json"))
           for a in attachments):
        scores["data_analysis"] = scores.get("data_analysis", 0.0) + 1.5
        reasons.setdefault("data_analysis", []).append("data file attached")
    if any(str(a.get("name", "")).lower().endswith((".py", ".js", ".ts", ".tsx", ".java", ".go", ".rs", ".cpp", ".c", ".cs", ".php", ".rb")) for a in attachments):
        scores["code"] = scores.get("code", 0.0) + 1.2
        reasons.setdefault("code", []).append("code file attached")

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    if not ranked or ranked[0][1] < 1.0:
        intent, confidence, signals = "chat", (0.8 if len(text) < 200 else 0.6), ["no specialised signals"]
    else:
        intent, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        # Debugging beats plain coding when error output is present and scores are close.
        if intent == "code" and scores.get("debug", 0) >= top - 0.6 and scores.get("debug", 0) >= 2.0:
            intent, top, second = "debug", scores["debug"], top
        confidence = min(0.97, 0.55 + (top - second) / 5 + min(top, 4) / 20)
        signals = reasons.get(intent, [])

    difficulty, dsignals = estimate_difficulty(text, intent, att_chars)
    if images:
        dsignals.append(f"{images} image{'s' if images > 1 else ''} attached")
    return Classification(intent, difficulty, confidence, "heuristic", [*signals, *dsignals], mode)


_EDIT_VERBS = _p(
    r"\b(change|make|add|remove|delete|update|replace|switch|turn|use|set|move|swap|rename|fix|tweak|adjust|"
    r"increase|decrease|bigger|smaller|darker|lighter|brighter|bolder|colou?r|font|headline|title|section|button|"
    r"background|image|logo|footer|navbar|menu|spacing|layout|animation|translate)\b"
)
_SITE_TARGETS = _p(
    r"\b(colou?rs?|palette|font|typography|headline|heading|title|section|button|cta|background|image|logo|footer|"
    r"header|navbar|nav|menu|spacing|padding|margin|layout|animation|page|site|website|hero|theme|dark|light|text|"
    r"copy|card|form|contact|pricing|gallery|about|faq|link|style|red|blue|green|orange|purple|pink|teal|gold|"
    r"yellow|black|white|gr[ae]y|mobile|responsive)\b"
)
_NEW_SITE = _p(r"\b(new|another|different|second|separate)\b[^.?!\n]{0,20}\b(website|site|landing ?page|page)\b|\bstart over\b|\bfrom scratch\b")


def is_site_edit(message: str, has_previous_site: bool) -> bool:
    """A follow-up like 'make it blue' after a build edits the site instead of starting over."""
    if not has_previous_site or _NEW_SITE.search(message):
        return False
    scores, _ = score_intents(message)
    strong_other = max((v for k, v in scores.items() if k not in ("website_build", "code")), default=0.0)
    return (bool(_EDIT_VERBS.search(message)) and bool(_SITE_TARGETS.search(message))
            and strong_other < 2.5 and len(message) < 1_200)
