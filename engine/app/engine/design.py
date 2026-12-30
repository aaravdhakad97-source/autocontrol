"""Design direction for generated websites, so they don't all come out as the same bland template.

1. An art direction picked for the business (a bakery gets warm and crafted, a law firm editorial, a dev
   tool dark and precise), each with its own type pairing, palette, layout moves and a signature detail.
   Several fit most businesses; the request's text picks one, so two bakeries don't look identical.
2. A craft bar every builder follows (hero, rhythm, motion, states, responsive) and what to avoid.
3. Real photos of the site's subject, given to the builder as URLs with credit. Without any key they come
   from Openverse (CC0 photos from StockSnap and rawpixel, free for any use); PEXELS_API_KEY or
   UNSPLASH_ACCESS_KEY in .env gives a larger choice. When nothing fits, the builder draws inline SVG
   instead of leaving grey boxes. Image links a model made up are swapped for real ones (fix_images).
4. richness(): a quick score of how designed a page is; a flat page gets one polish pass in Auto.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import env


@dataclass(frozen=True)
class Direction:
    key: str
    name: str
    fonts: str
    palette: str
    layout: str
    signature: str
    fits: str  # regex of businesses / words it suits; each option matches from the start of a word


DIRECTIONS: tuple[Direction, ...] = (
    Direction("warm-craft", "Warm & crafted",
              "Fraunces (display, use its soft optical sizes) + Inter or DM Sans (body)",
              "cream #FBF6EE, espresso #2B1D14, terracotta #C8553D, sage #8A9A5B accents; warm off-white sections",
              "big serif headline over a full-bleed photo or illustrated hero, rounded image masks, a hand-drawn underline SVG on one word, menu/products as an elegant list with dotted leaders",
              "a slowly rotating circular text badge (SVG textPath) like 'fresh every morning'",
              r"bak|cafe|coffee|restaurant|food|kitchen|bistro|teas?\b|pastr|chocolat|farm|florist|flower|candle|soap|craft|handmade|wine|brew|cater|cozy|rustic"),
    Direction("editorial", "Editorial serif",
              "Playfair Display or Cormorant Garamond (display) + Source Sans 3 (body)",
              "paper white #FAFAF7, ink #111, one deep accent (oxblood #7A1F2B or navy #1B2A4A), thin rules #DDD",
              "magazine layout: oversized serif headline, numbered sections, two-column text with drop cap, thin horizontal rules, pull quotes, generous margins",
              "section numbers in large outlined serif (01, 02…) and a sticky issue-style header",
              r"law\b|lawyer|legal|attorney|consult|financ|account|architect|journal|magazine|blog|author|writer|bookshop|bookstore|books\b|publish|museum|gallery|histor|universit|editorial"),
    Direction("swiss", "Swiss precision",
              "Inter Tight or Space Grotesk (headings, tight tracking) + Inter (body)",
              "white #FFF, black #0A0A0A, one signal color (#FF4D00 or #0047FF) used sparingly, grey #6B6B6B",
              "strict 12-column grid, huge left-aligned type, asymmetric whitespace, project grid with hover reveal, index-style lists",
              "a live clock/location line in the header and hover-follow image previews on the project list",
              r"portfolio|designer|studio|agency|photograph|creative|freelanc|architect|branding|art director|minimal|swiss"),
    Direction("dark-tech", "Dark & precise",
              "Geist or Inter (UI) + JetBrains Mono (code accents)",
              "near-black #0B0D10, panels #13161B, text #E8EAED, one electric accent (#7CFFB2 or #6EA8FF), hairline borders rgba(255,255,255,.08)",
              "product hero with a crafted UI mock-up (HTML/CSS, not an image), bento grid of features of different sizes, code block with syntax colours, logos only if provided",
              "a subtle animated grid or dotted background with a spotlight that follows the cursor (pointer-events none, reduced-motion aware)",
              r"saas|software|apps?\b|apis?\b|developer|dev tool|startup|ai\b|platform|cloud|data\b|analytics|crypto|web3|security|cyber|tech|automation|futuristic"),
    Direction("bold-pop", "Bold & playful",
              "Bricolage Grotesque or Syne (display, heavy) + Manrope (body)",
              "saturated pairs: cobalt #2D5BFF + lemon #FFE14D + pink #FF7AB6 on off-white #FFFDF7, thick black #111 outlines",
              "chunky cards with 2px borders and hard offset shadows (4px 4px 0 #111), stickers and tilted labels, marquee band of keywords, big rounded buttons",
              "an infinite marquee strip and cards that tilt slightly on hover",
              r"kid|toy|game|gaming|event|festival|party|music|bands?\b|club|pets?\b|dog|cats?\b|pupp|kitten|vet\b|candy|ice cream|snack|fun\b|school|camp\b|creator|youtube|streamer|playful|colou?rful"),
    Direction("luxury", "Quiet luxury",
              "Cormorant (display, light weights, wide tracking for small caps) + Jost (body)",
              "ivory #F6F2EA, charcoal #1C1B19, champagne #B89B72, deep green #1F3B2D accents",
              "slow, spacious layout: full-height hero image with tiny caps navigation, alternating image/text bands, centered statements, fine 1px lines",
              "letter-spaced small caps labels and a fade-in parallax image band (reduced-motion aware)",
              r"hotel|resort|spas?\b|salon|beauty|jewel|fashion|boutique|real estate|villa|wedding|perfume|watches|interior|yacht|luxur|elegant|premium"),
    Direction("fresh-health", "Fresh & calm",
              "Plus Jakarta Sans (headings) + Inter (body)",
              "white #FFF, mint #E8F5EE, deep teal #0F5257, coral #FF8A65 for actions, soft shadows",
              "friendly hero with rounded blob shapes behind a photo, icon-led service grid, step-by-step process, booking CTA band, reassuring FAQ",
              "soft organic SVG blobs that slowly morph (CSS animation, reduced-motion aware)",
              r"health|clinic|doctor|dent|therap|yoga|fitness|gym|wellness|nutrition|medical|care\b|pharma|physio|meditat|coach"),
    Direction("brutalist", "Raw & brutalist",
              "Archivo Black or Anton (display) + IBM Plex Mono (body)",
              "concrete #E7E5E0, black #000, one loud accent (#FF3B00 or #D4FF00)",
              "visible grid lines, oversized type that bleeds off the edge, raw borders, uppercase labels, deliberate asymmetry, hard hover states (invert colours)",
              "a giant headline that scrolls horizontally and a ticker of facts",
              r"streetwear|skate|records?\b|zines?\b|underground|tattoo|barber|garage|workshop|print|poster|motorcycle|brutalis|grunge"),
    Direction("soft-modern", "Soft modern",
              "Outfit or Satoshi-like Sora (headings) + Inter (body)",
              "lavender-grey #F4F4F8, slate #1E2230, accent periwinkle #5B6CFF, peach #FFB38A, large soft radii (20-28px)",
              "centered hero with a floating product card stack, feature rows alternating sides, testimonials only if provided, pricing cards with one highlighted",
              "cards that lift with a soft shadow and a gentle gradient border on hover",
              r"product|service|business|company|agency|course|education|community|nonprofit|charity|church|local|shop|store|ecommerce|retail"),
    Direction("outdoors", "Earthy outdoors",
              "Barlow Condensed (headings, uppercase) + Barlow (body)",
              "forest #1F3A2B, sand #E9DFC9, rust #B5532E, sky #9CC3D5, natural photo-led",
              "full-bleed landscape hero, trip/route cards with difficulty badges, map-like SVG line art, gear lists, booking form",
              "a topographic contour-line SVG pattern behind sections",
              r"travel|tours?\b|touris|hik|trek|adventure|camping|outdoor|surf|ski\b|skiing|bike|cycling|nature|eco\b|garden|landscap|safari|fishing|mountain|guesthouse|homestay"),
)
BY_KEY = {d.key: d for d in DIRECTIONS}


GENERIC = "soft-modern"  # "shop", "service", "business": only when nothing says what kind


def pick(prompt: str) -> Direction:
    """The direction that fits the business best: the most matching words win, and the prompt itself breaks
    ties, so two similar sites don't come out alike."""
    text = prompt.lower()
    hits = {d.key: len(set(re.findall(rf"\b(?:{d.fits})", text))) for d in DIRECTIONS}
    best = max((n for key, n in hits.items() if key != GENERIC), default=0)
    if best:
        pool = [d for d in DIRECTIONS if hits[d.key] == best and d.key != GENERIC]
    elif hits[GENERIC]:
        pool = [BY_KEY[GENERIC]]
    else:
        pool = [BY_KEY[GENERIC], BY_KEY["swiss"], BY_KEY["editorial"], BY_KEY["dark-tech"]]
    seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
    return pool[seed % len(pool)]


def direction_block(d: Direction) -> str:
    return (f"## Art direction: {d.name}\n"
            f"- Type: {d.fonts} (Google Fonts)\n- Palette: {d.palette}\n- Layout moves: {d.layout}\n"
            f"- Signature detail: {d.signature}\n"
            "Use it as a strong starting point; adapt it if the user asked for specific colours, fonts or a style.")


CRAFT_BAR = """## Quality bar (this is what separates a studio site from a template)
- Hero: a specific, benefit-led headline (never "Welcome to…"), one supporting line, a primary and a secondary action, and a real visual: a photo, a composed inline-SVG illustration, or a crafted HTML/CSS product mock-up. Never an empty grey box. At 1280x800 the visual must already be visible beside or behind the headline, never pushed below it, and there is no large empty area in the first screen.
- 7+ sections with different layouts: e.g. hero, proof/intro band, features as a bento or alternating rows, a dark or coloured contrast section, process/how-it-works, offer/menu/pricing (only with facts given), FAQ, a strong final call to action, a real footer.
- Typography does the heavy lifting: a display size of clamp(2.8rem, 7vw, 6rem) for the hero, a clear scale, tight letter-spacing on big headings, 60-75 character body lines. Leave clear space (24px or more) between the headline, the text and the buttons. No drop caps in a hero.
- Depth: this is a finished site, not a sketch. Expect 350-700 lines: every section fully written with specific, believable detail for this business (services with what is included, opening hours, how booking works, answers people really ask). Mark facts you had to assume (prices, phone, address) as easy to replace, e.g. "From ₹799 (edit me)".
- Colour with intent: at least one section on a strong colour or dark background, and no two neighbouring sections that look alike.
- Motion with taste: elements reveal on scroll (IntersectionObserver adding a class; transform + opacity, 500-700ms, staggered; everything stays visible if the script doesn't run), buttons and cards have hover/focus states, a sticky header that gains a background after scrolling, smooth anchor scrolling. Wrap motion in @media (prefers-reduced-motion: no-preference).
- Clean layout: nothing ever sits on top of text. Decorative numbers go above or beside their heading, never behind it; a photo inside a card gets its own grid column or row, with the text in the other. Under a centred heading, a paragraph with a max-width also needs margin-inline: auto.
- Facts: the business name, area, address, phone, hours and awards come from the user. If the user gave none, pick a plausible name, but write contact details as obvious blanks ("[Your address]", "[Your phone]") and never name a neighbourhood, a founding year or a number of customers the user didn't mention.
- Details: a favicon via an inline SVG data URL, a mobile menu that actually opens, :focus-visible outlines, form validation with a friendly success message, consistent radius and spacing scale (CSS custom properties), selection colour, alt text.
- Avoid the generated look: no purple-to-blue gradient by default, no glassmorphism everywhere, no emoji as icons (draw small inline SVG icons), no gradient text on every heading, no three identical cards as the whole page, no lorem ipsum, no fake testimonials, ratings, client logos or statistics (if the user gave none, leave those sections out or use clearly labelled placeholders like "[Your review here]")."""


def images_rule(photos: list[dict[str, str]]) -> str:
    if photos:
        listing = "\n".join(f"- {p['url']}  ({p['alt']}; photo: {p['credit']})" for p in photos)
        return ("## Photos you may use (real, licensed for free use; use these exact URLs, no others)\n"
                f"{listing}\nUse at least {min(4, len(photos))} of them, the best one large in the hero. They are about "
                "960-1600px wide: object-fit: cover, a max width or a colour overlay when full-bleed, meaningful alt text, "
                "loading=\"lazy\" below the fold, and one small photo credit line in the footer (the names above).")
    return ("## Images\nNo photo library had fitting pictures, so don't link to external images (they would break). Instead compose "
            "visuals in code: inline SVG illustrations (scenes, objects, patterns, icons), CSS shapes and textures, and "
            "HTML/CSS mock-ups. Make them specific to the subject (a croissant for a bakery, a terminal for a dev tool).")


# ------------------------------------------------------------------ stock photos
_PHOTO_STOP = set("""a an the and or for with my our your of to in on at website site landing page build make create
    design me please new modern simple beautiful nice professional business company one shop store service services
    where which that who people customers visitors can could should would be able see book buy order need want wants
    like just some get give have has they them their small local best good great homepage web online called named""".split())
_SUBJECT = re.compile(r"\b(?:for|of|about)\s+(?:my|our|a|an|the|his|her|their)?\s*([^,.;:!?\n]{3,80})", re.I)
_SUBJECT_END = re.compile(r"\b(?:in|at|near|with|that|where|which|who|called|named|so|and)\b.*", re.I)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _PHOTO_STOP]


def photo_query(prompt: str) -> str:
    """The site's subject in a word or two: "a website for my dog grooming shop in Jaipur, ..." -> "dog grooming"."""
    for match in _SUBJECT.finditer(prompt):
        words = _words(_SUBJECT_END.sub("", match.group(1)))
        if words:
            return " ".join(words[:2])
    return " ".join(_words(prompt)[:2]) or "workspace"


# What to look for when the business itself isn't something photo libraries have a word for.
_SCENES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"homestay|guesthouse|cottage|lodge|hostel|airbnb|bed and breakfast|b&b", ("cabin", "bedroom", "mountain")),
    (r"hotel|resort|villa", ("hotel", "bedroom", "pool")),
    (r"law\b|lawyer|legal|attorney|accountant|tax|consult|financ|insurance", ("office", "meeting", "documents")),
    (r"dog|pupp|pets?\b|groom(?:ing|er)|vet\b", ("dog", "puppy")),
    (r"cafe|coffee", ("coffee", "cafe")), (r"bak(?:ery|er|ing)|pastr|cake", ("bakery", "bread", "cake")),
    (r"restaurant|food|kitchen|tiffin|cater|dhaba", ("restaurant", "cooking", "food")),
    (r"gym|fitness|workout|trainer|crossfit", ("gym", "fitness")), (r"yoga|meditat|wellness", ("yoga", "nature")),
    (r"salon|beauty|makeup|hair|parlou?r|spa\b", ("salon", "hair", "makeup")), (r"barber", ("barber", "hair")),
    (r"dent|clinic|doctor|medical|hospital|physio", ("dentist", "doctor", "clinic")),
    (r"photograph", ("camera", "landscape", "portrait")), (r"wedding|event", ("wedding", "flowers", "party")),
    (r"real estate|property|interior|architect|construction|builder", ("interior", "architecture", "house")),
    (r"travel|tour|trek|hik|adventure|camp", ("mountains", "hiking", "travel")), (r"garden|plant|nursery|florist|flower", ("plants", "flowers")),
    (r"school|tutor|coaching|course|class|college|educat", ("students", "books", "classroom")),
    (r"cloth|fashion|boutique|apparel|jewel", ("fashion", "clothes")), (r"car\b|garage|mechanic|auto\b|bike", ("car", "mechanic")),
    (r"saas|software|\bapp\b|startup|agency|developer|tech|platform", ("laptop", "workspace", "team")),
    (r"furniture|carpent|wood|craft|handmade|pottery", ("workshop", "wood", "craft")), (r"farm|organic|dairy", ("farm", "vegetables")),
)


def scenes(prompt: str) -> list[str]:
    text = prompt.lower()
    return [q for pattern, found in _SCENES if re.search(rf"\b(?:{pattern})", text) for q in found][:5]


def photo_queries(prompt: str, suggested: list[str] | None = None) -> list[str]:
    """What to search for, most specific first. `suggested` comes from the model that read the request."""
    out: list[str] = []
    for raw in [*(suggested or []), photo_query(prompt), *scenes(prompt)]:
        query = " ".join(re.findall(r"[a-z]+", str(raw).lower())[:3])
        if len(query) > 2 and query not in out:
            out.append(query)
    return out[:6]


def photo_provider() -> str:
    if env("PEXELS_API_KEY").strip():
        return "pexels"
    if env("UNSPLASH_ACCESS_KEY").strip():
        return "unsplash"
    return "off" if env("SITE_PHOTOS").strip().lower() in ("off", "0", "false", "no") else "openverse"


_PHOTO_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, str]]]] = {}
_PHOTO_TTL_S = 24 * 3600
OPENVERSE_HOSTS = ("https://cdn.stocksnap.io/", "https://images.rawpixel.com/")


async def _search(http: httpx.AsyncClient, provider: str, query: str, count: int) -> list[dict[str, str]]:
    if provider == "pexels":
        resp = await http.get("https://api.pexels.com/v1/search", params={"query": query, "per_page": count,
                              "orientation": "landscape"}, headers={"Authorization": env("PEXELS_API_KEY").strip()},
                              timeout=8.0)
        resp.raise_for_status()
        out = []
        for p in resp.json().get("photos") or []:
            url = str((p.get("src") or {}).get("large2x") or (p.get("src") or {}).get("large") or "")
            if url.startswith("https://images.pexels.com/"):
                out.append({"url": url, "alt": str(p.get("alt") or query)[:120],
                            "credit": f"{str(p.get('photographer') or 'Pexels')[:60]} / Pexels"})
        return out
    if provider == "unsplash":
        resp = await http.get("https://api.unsplash.com/search/photos", params={"query": query, "per_page": count,
                              "orientation": "landscape", "content_filter": "high"},
                              headers={"Authorization": f"Client-ID {env('UNSPLASH_ACCESS_KEY').strip()}",
                                       "Accept-Version": "v1"}, timeout=8.0)
        resp.raise_for_status()
        out = []
        for p in resp.json().get("results") or []:
            raw = str((p.get("urls") or {}).get("regular") or "")
            if raw.startswith("https://images.unsplash.com/"):
                name = str((p.get("user") or {}).get("name") or "Unsplash")[:60]
                out.append({"url": raw, "alt": str(p.get("alt_description") or query)[:120], "credit": f"{name} / Unsplash"})
        return out
    # Openverse: no key needed. Only public-domain photographs, only from the two stock-photo collections.
    resp = await http.get("https://api.openverse.org/v1/images/", params={
        "q": query, "source": "stocksnap,rawpixel", "category": "photograph", "license": "cc0,pdm",
        "page_size": 20, "mature": "false"}, timeout=8.0)
    resp.raise_for_status()
    wanted = query.split()
    ranked: list[tuple[int, dict[str, str]]] = []
    for p in resp.json().get("results") or []:
        url = str(p.get("url") or "")
        width, height = int(p.get("width") or 0), int(p.get("height") or 0)
        if not url.startswith(OPENVERSE_HOSTS) or width < 1200 or height <= 0 or not 0.65 <= width / height <= 2.4:
            continue
        title = str(p.get("title") or "")
        tags = [str(g.get("name") or "") for g in p.get("tags") or []]
        text = f"{title} {' '.join(tags)}".lower()
        hits = sum(1 for w in wanted if w.rstrip("s") in text)
        if not hits or re.search(r"painting|drawing|vintage|illustration|engraving|cartoon|antique|logo|retro", text):
            continue
        stock = url.startswith(OPENVERSE_HOSTS[0])
        about = ", ".join(dict.fromkeys(t for t in tags if t))[:90]
        who = re.sub(r"%u?[0-9A-Fa-f]{2,4}", " ", str(p.get("creator") or "")).strip()[:50]
        where = "StockSnap" if stock else "rawpixel"
        ranked.append((hits * 2 + stock, {"url": url, "alt": (f"{title}: {about}" if title else about)[:140] or query,
                                          "credit": f"{who} / {where}" if who else where}))
    ranked.sort(key=lambda item: -item[0])
    return [photo for _, photo in ranked]


async def find_photos(http: httpx.AsyncClient, prompt: str, count: int = 8,
                      suggested: list[str] | None = None) -> list[dict[str, str]]:
    """Photos of the site's subject, or [] (switched off, nothing fitting, or the service failed)."""
    provider = photo_provider()
    if provider == "off":
        return []

    async def one(query: str) -> list[dict[str, str]]:
        key = (provider, query)
        cached = _PHOTO_CACHE.get(key)
        if cached and time.monotonic() - cached[0] < _PHOTO_TTL_S:
            return cached[1]
        try:
            found = await _search(http, provider, query, count)
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            return []
        if len(_PHOTO_CACHE) > 500:
            _PHOTO_CACHE.clear()
        _PHOTO_CACHE[key] = (time.monotonic(), found)
        return found

    results = await asyncio.gather(*(one(q) for q in photo_queries(prompt, suggested)))
    out: list[dict[str, str]] = []
    seen: dict[str, int] = {}
    for found in results:  # most specific search first; at most two from one series of near-identical shots
        for photo in found:
            series = photo["alt"].split(":")[0].lower() + photo["credit"]
            if any(p["url"] == photo["url"] for p in out) or seen.get(series, 0) >= 2:
                continue
            seen[series] = seen.get(series, 0) + 1
            out.append(photo)
            if len(out) >= count:
                return out
    return out


_IMG_SRC = re.compile(r"""(<(?:img|source)\b[^>]*?\bsrc(?:set)?\s*=\s*)(["'])(https?://[^"']+)\2""", re.I)
_CSS_URL = re.compile(r"""url\(\s*(["']?)(https?://[^"')]+)\1\s*\)""", re.I)
_BLANK = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 10'%3E%3Crect width='16' height='10' "
          "fill='%23d9d4c8'/%3E%3C/svg%3E")


def fix_images(html: str, photos: list[dict[str, str]], prompt: str = "") -> tuple[str, int]:
    """Swap picture links the model made up (they would show as broken images) for the real photos.
    Links the user wrote in the request stay. Returns (html, how many were swapped)."""
    allowed = {p["url"] for p in photos}
    spare = [p["url"] for p in photos if p["url"] not in html] or [p["url"] for p in photos]
    swapped = 0

    def good(url: str) -> bool:
        url = url.replace("&amp;", "&")
        return url in allowed or url in prompt or "fonts.g" in url

    def real() -> str:
        nonlocal swapped
        url = spare[swapped % len(spare)] if spare else _BLANK
        swapped += 1
        return url

    html = _IMG_SRC.sub(lambda m: m.group(0) if good(m.group(3)) else f'{m.group(1)}"{real()}"', html)
    html = _CSS_URL.sub(lambda m: m.group(0) if good(m.group(2)) else f'url("{real()}")', html)
    return html, swapped


# The slip models make most: "p { max-width: 65ch }" inside a centred section leaves the line hanging to the left.
_CENTER_FIX = ("<script>document.querySelectorAll('p').forEach(function(p){var s=getComputedStyle(p);"
               "if(s.textAlign==='center'&&s.maxWidth!=='none')p.style.marginInline='auto'})</script>")


def fix_layout(html: str) -> str:
    css = " ".join(re.findall(r"<style[^>]*>([\s\S]*?)</style>", html, re.I))
    if (_CENTER_FIX in html or not re.search(r"max-width:\s*[\d.]+(?:ch|px|rem|em)", css)
            or not re.search(r"text-align:\s*center", css)):
        return html
    at = html.lower().rfind("</body>")
    return f"{html[:at]}{_CENTER_FIX}\n{html[at:]}" if at > 0 else html


# ------------------------------------------------------------------ how designed is a page?
def richness(html: str, photos: list[dict[str, str]] | None = None) -> tuple[int, list[str]]:
    """(score 0-10, what's missing). Cheap signals of a crafted page, not a judgement of taste."""
    lowered = html.lower()
    css = " ".join(re.findall(r"<style[^>]*>([\s\S]*?)</style>", lowered))
    missing: list[str] = []
    # The first screen: from the start of the body to the end of the first section after the headline.
    start = max(lowered.find("<body"), 0)
    end = lowered.find("</section", lowered.find("<h1", start))
    first = lowered[start:end if end > 0 else start + 4_000]
    hero_rule = re.search(r"\.?hero[^{]*\{[^}]*url\(", css)
    checks: list[tuple[bool, str]] = [
        (lowered.count("<section") + lowered.count("<footer") >= 6, "more sections with distinct layouts"),
        ("fonts.googleapis.com" in lowered, "a deliberate Google Fonts pairing"),
        (css.count("@media") >= 2, "responsive breakpoints for tablet and phone"),
        (":hover" in css and "transition" in css, "hover states with transitions"),
        ("intersectionobserver" in lowered or "@keyframes" in css, "tasteful motion (scroll reveals)"),
        ("<img" in first or "url(" in first or bool(hero_rule) or first.count("<path") + first.count("<circle") >= 4,
         "a large visual in the first screen, beside or behind the headline"),
        ("--" in css and ":root" in css, "a design system in CSS custom properties"),
        (css.count("display:grid") + css.count("display: grid") + css.count("grid-template") >= 3,
         "varied grid layouts (bento, split, alternating rows)"),
        (":focus" in css, "visible keyboard focus styles"),
        (len(html) > 16_000, "much more depth: fuller sections with specific, useful content"),
        (len(css) > 6_000, "richer styling: distinct section backgrounds, refined cards, details and states"),
        ("clamp(" in css, "fluid display type with clamp()"),
    ]
    if photos:
        used = sum(1 for p in photos if p["url"].lower() in lowered or p["url"].lower().replace("&", "&amp;") in lowered)
        checks.append((used >= min(3, len(photos)), "the supplied photos, used large and often"))
    for ok, what in checks:
        if not ok:
            missing.append(what)
    return round(10 * (len(checks) - len(missing)) / len(checks)), missing


def polish_request(missing: list[str]) -> str:
    return ("Make this website look like a premium, studio-designed site while keeping its content, brand and structure. "
            "Specifically add: " + "; ".join(missing) + ". Strengthen the hero and visual rhythm, keep it accessible "
            "and responsive, and don't invent testimonials, logos or statistics.")


def context_for(prompt: str, photos: list[dict[str, str]]) -> str:
    return "\n\n".join([direction_block(pick(prompt)), CRAFT_BAR, images_rule(photos)])


def summary(prompt: str) -> dict[str, Any]:
    d = pick(prompt)
    return {"direction": d.name, "fonts": d.fonts}
