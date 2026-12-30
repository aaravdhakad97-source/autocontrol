"""Prompt-aware content for the simulated providers.

Simulated models exist so you can click through the whole product (routing, team
mode, failover, credits, website builder) before any API key is connected. Every
reply says clearly that it is simulated and never invents facts or sources; the
website builder produces a real, working page from templates.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import date
from html import escape
from string import Template
from typing import Any

from .base import GenerateRequest, ModelSpec


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def last_user_text(req: GenerateRequest) -> str:
    for message in reversed(req.messages):
        if message.get("role") == "user" and isinstance(message.get("content"), str):
            return message["content"]
    return ""


def _snippet(text: str, limit: int = 140) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"<file[\s\S]*?</file>", "[attached file]", text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _banner(model: ModelSpec) -> str:
    return (
        f"> 🧪 **Simulated answer** from *{model.display_name}*. No provider key is connected yet, so this reply "
        "comes from the built-in simulator. Add a key to `.env` and this same request is routed to a live model."
    )


# ---------------------------------------------------------------------------
# Website builder
# ---------------------------------------------------------------------------
_PALETTES = [
    dict(bg="#0b0d17", fg="#eef1ff", muted="#9aa3c7", card="#141831", accent="#7c5cff", accent2="#22d3ee"),
    dict(bg="#0f0f10", fg="#f5f5f4", muted="#a8a29e", card="#1c1b1d", accent="#f97316", accent2="#facc15"),
    dict(bg="#06140f", fg="#ecfdf5", muted="#94b8a8", card="#0e2219", accent="#10b981", accent2="#a3e635"),
    dict(bg="#faf7f2", fg="#1f1b16", muted="#6b6257", card="#ffffff", accent="#c2410c", accent2="#d97706"),
    dict(bg="#f7f9fc", fg="#0f172a", muted="#5b677d", card="#ffffff", accent="#2563eb", accent2="#7c3aed"),
    dict(bg="#140b14", fg="#fdf2f8", muted="#c4a5b9", card="#22121f", accent="#ec4899", accent2="#8b5cf6"),
]
_COLOR_WORDS = {
    "blue": ("#2563eb", "#06b6d4"), "green": ("#10b981", "#84cc16"), "red": ("#ef4444", "#f97316"),
    "orange": ("#f97316", "#facc15"), "purple": ("#8b5cf6", "#ec4899"), "pink": ("#ec4899", "#f472b6"),
    "teal": ("#14b8a6", "#22d3ee"), "gold": ("#d4a017", "#f59e0b"), "yellow": ("#eab308", "#f97316"),
}
_FONTS = [("Sora", "Inter"), ("Space Grotesk", "Inter"), ("Playfair Display", "Inter"), ("Outfit", "DM Sans"), ("Plus Jakarta Sans", "Plus Jakarta Sans")]

_KINDS: dict[str, dict[str, Any]] = {
    "portfolio": dict(
        match=r"portfolio|photograph|designer|artist|illustrat|developer|freelanc|personal site|resume|\bcv\b",
        eyebrow="Selected work", headline="Crafting <span>{subject}</span> work that stays with people",
        sub="An independent {subject} portfolio: thoughtful projects, a clear process and an easy way to start working together.",
        features=[("✦", "Signature projects", "A curated set of case studies that show the thinking behind every result."),
                  ("◎", "Clear process", "Discovery, concept, refinement and delivery, with you involved at every step."),
                  ("⚡", "Fast turnaround", "Focused sprints and quick feedback loops keep projects moving."),
                  ("♥", "Built for you", "Every project is tailored to your goals, audience and brand.")],
        about="Hi, I make things for people who care about details", cta="Have a project in mind?", button="Start a project",
        nav=["Work", "Process", "About", "Contact"]),
    "restaurant": dict(
        match=r"restaurant|caf[eé]|coffee|bakery|bistro|bar\b|pizza|food|kitchen|diner|tea house|brunch",
        eyebrow="Now serving", headline="Fresh <span>{subject}</span>, made with care every day",
        sub="Seasonal ingredients, a warm room and a menu worth coming back for. Book a table or order ahead in seconds.",
        features=[("☕", "Seasonal menu", "Dishes that change with the market, cooked from scratch each morning."),
                  ("🌿", "Local sourcing", "We work with nearby growers and roasters we know by name."),
                  ("🕒", "Open early & late", "From first coffee to last dessert, we're here when you are."),
                  ("🎉", "Private events", "Celebrate with us: tailored menus for groups of every size.")],
        about="A neighbourhood place with a simple idea", cta="Save your seat", button="Book a table",
        nav=["Menu", "Story", "Visit", "Book"]),
    "saas": dict(
        match=r"saas|startup|app\b|software|platform|product|tool|dashboard|ai\b|api\b|tech",
        eyebrow="Introducing", headline="The smarter way to run your <span>{subject}</span>",
        sub="Automate the busywork, see what matters at a glance and ship faster with a tool your whole team will actually use.",
        features=[("⚡", "Instant setup", "Connect your tools in minutes. No migration projects, no consultants."),
                  ("📊", "Live insights", "Dashboards that update in real time and highlight what needs attention."),
                  ("🔒", "Secure by default", "Role-based access, audit logs and encryption at rest and in transit."),
                  ("🤝", "Built for teams", "Comments, mentions and shared views keep everyone aligned.")],
        about="Built by people who were tired of clunky tools", cta="Start your free trial", button="Get started free",
        nav=["Product", "Features", "Pricing", "Sign in"]),
    "fitness": dict(
        match=r"gym|fitness|yoga|pilates|trainer|workout|crossfit|wellness|spa|studio",
        eyebrow="Train with purpose", headline="Stronger every week with <span>{subject}</span>",
        sub="Coaching, classes and programs designed around your goals, whether you're just starting or chasing a new PR.",
        features=[("💪", "Personal coaching", "1:1 sessions with certified coaches who track your progress."),
                  ("🧘", "Classes for everyone", "From mobility to HIIT, find a class that fits your day."),
                  ("📅", "Flexible plans", "Book, pause or switch plans anytime from your phone."),
                  ("🥗", "Nutrition guidance", "Simple, sustainable habits that support your training.")],
        about="A community that shows up for each other", cta="Your first class is on us", button="Claim free class",
        nav=["Classes", "Coaches", "Plans", "Join"]),
    "event": dict(
        match=r"event|conference|wedding|summit|festival|meetup|hackathon|concert|launch party",
        eyebrow="Save the date", headline="Join us at <span>{subject}</span>",
        sub="A day of great talks, real conversations and the people shaping what comes next. Seats are limited.",
        features=[("🎤", "Inspiring speakers", "Practitioners sharing what actually worked, and what didn't."),
                  ("🤝", "Real networking", "Small-group sessions designed for meaningful connections."),
                  ("🛠️", "Hands-on workshops", "Leave with skills you can use the very next day."),
                  ("🎟️", "Simple tickets", "Clear pricing, instant confirmation, easy transfers.")],
        about="Why we're bringing everyone together", cta="Get your ticket", button="Reserve a seat",
        nav=["Agenda", "Speakers", "Venue", "Tickets"]),
    "shop": dict(
        match=r"shop|store|boutique|ecommerce|e-commerce|brand|clothing|fashion|jewel|candle|skincare|merch",
        eyebrow="New collection", headline="Thoughtfully made <span>{subject}</span>",
        sub="Small-batch pieces designed to last, shipped with care and backed by easy returns.",
        features=[("✨", "Crafted in small batches", "Every piece is made with attention to quality and detail."),
                  ("🚚", "Fast, tracked shipping", "Orders leave our studio within two business days."),
                  ("↺", "Easy returns", "Not quite right? Send it back within 30 days."),
                  ("🌱", "Responsible materials", "We choose materials and partners we're proud of.")],
        about="Made with intention, from first sketch to doorstep", cta="Join the list for early access", button="Notify me",
        nav=["Shop", "Collections", "About", "Cart"]),
    "nonprofit": dict(
        match=r"nonprofit|non-profit|charity|ngo|foundation|volunteer|donat|community",
        eyebrow="Make a difference", headline="Together for <span>{subject}</span>",
        sub="Every contribution turns into real support on the ground. See where help goes and how you can join in.",
        features=[("🤲", "Direct impact", "Programs designed with and for the communities we serve."),
                  ("📣", "Transparent reporting", "Clear updates on where every contribution goes."),
                  ("🙋", "Volunteer with us", "Flexible ways to give your time and skills."),
                  ("🌍", "Lasting change", "Long-term partnerships, not one-off projects.")],
        about="Why this work matters", cta="Be part of it", button="Donate now",
        nav=["Mission", "Programs", "Get involved", "Donate"]),
    "generic": dict(
        match=r".",
        eyebrow="Welcome", headline="Everything you need for <span>{subject}</span>",
        sub="A modern, focused experience that helps people understand what you offer and take the next step with confidence.",
        features=[("⚡", "Fast and simple", "Get started in minutes with a process that stays out of your way."),
                  ("🎯", "Focused on results", "Every detail is designed around what matters most to you."),
                  ("🔒", "Trustworthy", "Clear policies, secure handling and real people behind the service."),
                  ("💬", "Here to help", "Friendly support whenever you have a question.")],
        about="Our story", cta="Ready to get started?", button="Get in touch",
        nav=["Features", "About", "FAQ", "Contact"]),
}


def _site_brief(prompt: str) -> dict[str, Any]:
    text = prompt.strip()
    kind = next(k for k, v in _KINDS.items() if re.search(v["match"], text, re.I))
    name_match = re.search(r"\b(?:called|named)\s+[\"“']?([A-Za-z0-9][\w&' .-]{1,40}?)[\"”']?(?=[,.!?]|\s+(?:for|with|that|which|and|in)\b|$)", text, re.I)
    subject_match = re.search(
        r"\bfor\s+(?:a|an|my|our|the)?\s*([a-z][\w' &-]{2,40}?)(?=[,.!?]|\s+(?:with|that|which|who|and|in|using|called|named|to)\b|$)",
        text, re.I,
    )
    subject = (subject_match.group(1).strip() if subject_match else "").lower()
    if not subject:
        about = re.search(r"\b(?:website|site|page|landing page)\s+(?:about|on)\s+([a-z][\w' &-]{2,40})", text, re.I)
        subject = about.group(1).strip().lower() if about else {"portfolio": "creative", "restaurant": "food",
                                                                    "saas": "business", "fitness": "fitness",
                                                                    "event": "the event", "shop": "goods",
                                                                    "nonprofit": "our community"}.get(kind, "your business")
    name = name_match.group(1).strip() if name_match else ""
    if not name:
        core = re.sub(r"^(?:the|a|an|my|our)\s+", "", subject).strip().title() or "Studio"
        name = {"portfolio": f"{core} Studio", "restaurant": f"The {core} House", "saas": f"{core}ly",
                "fitness": f"{core} Collective", "event": f"{core} Summit", "shop": f"{core} & Co.",
                "nonprofit": f"{core} Foundation"}.get(kind, f"{core} Co.")
    rnd = random.Random(_seed(text))
    palette = dict(rnd.choice(_PALETTES))
    lowered = text.lower()
    if re.search(r"\b(light|white|minimal|clean)\b", lowered) and palette["bg"].startswith("#0"):
        palette = dict(_PALETTES[4])
    if re.search(r"\b(dark|black|night)\b", lowered) and not palette["bg"].startswith("#0"):
        palette = dict(_PALETTES[0])
    for word, (accent, accent2) in _COLOR_WORDS.items():
        if re.search(rf"\b{word}\b", lowered):
            palette.update(accent=accent, accent2=accent2)
            break
    heading_font, body_font = rnd.choice(_FONTS)
    return dict(kind=kind, name=name[:40], subject=subject[:40], palette=palette, heading_font=heading_font, body_font=body_font)


def website_plan(prompt: str) -> str:
    b = _site_brief(prompt)
    k = _KINDS[b["kind"]]
    sections = "\n".join(f"{i}. **{s}** - {d}" for i, (s, d) in enumerate([
        ("Navigation", "sticky, anchors to every section, primary CTA"),
        ("Hero", "headline, one-line value proposition, two CTAs"),
        (k["nav"][0], "four benefit cards with icons"),
        ("About", "short story + three highlights"),
        ("Call to action", "email capture with friendly confirmation"),
        ("Footer", "brand, links, copyright"),
    ], start=1))
    p = b["palette"]
    return (
        f"### Build plan - {b['name']}\n\n**Goal:** a {b['kind']} landing page for {b['subject']} that turns visitors into "
        f"{'customers' if b['kind'] in ('shop', 'saas', 'restaurant') else 'enquiries'}.\n\n**Audience:** people looking for "
        f"{b['subject']} who decide quickly on their phone.\n\n**Brand & tone:** warm, confident, concise.\n\n**Sections:**\n"
        f"{sections}\n\n**Visual direction:** {('dark' if p['bg'].startswith('#0') or p['bg'].startswith('#1') else 'light')}"
        f" theme · accent {p['accent']} → {p['accent2']} · {b['heading_font']} + {b['body_font']}.\n\n"
        "**Interactions:** scroll-reveal, hover lift on cards, smooth anchor scrolling."
    )


def website_copy(prompt: str) -> str:
    b = _site_brief(prompt)
    k = _KINDS[b["kind"]]
    features = "\n".join(f"- **{t}:** {d}" for _, t, d in k["features"])
    headline = re.sub(r"</?span>", "", k["headline"].format(subject=b["subject"]))
    return (
        f"## Hero\n**{headline}**\n\n{k['sub'].format(subject=b['subject'])}\n\nButtons: *{k['button']}* · *Learn more*\n\n"
        f"## {k['nav'][0]}\n{features}\n\n## About\n**{k['about']}**\n\n{b['name']} started with a simple belief: "
        f"{b['subject']} should feel personal, effortless and genuinely good.\n\n## Call to action\n**{k['cta']}**\n\n"
        f"Leave your email and we'll reply within one business day.\n\n## Footer\n© {date.today().year} {b['name']}."
    )


def website_design(prompt: str) -> str:
    b = _site_brief(prompt)
    p = b["palette"]
    return (
        f"Type: **{b['heading_font']}** for headings, **{b['body_font']}** for body (1.6 line height). "
        "Spacing scale 4/8/16/24/40/64px, max width 1120px, cards with soft borders and a hover lift.\n\n"
        f"```css\n:root {{\n  --bg: {p['bg']};\n  --fg: {p['fg']};\n  --muted: {p['muted']};\n  --card: {p['card']};\n"
        f"  --accent: {p['accent']};\n  --accent-2: {p['accent2']};\n  --radius: 18px;\n"
        "  --shadow: 0 20px 50px -24px rgba(0, 0, 0, 0.45);\n}\n```"
    )


_SITE = Template("""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$name</title>
<meta name="description" content="$description">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=$font_url&display=swap" rel="stylesheet">
<style>
:root{--bg:$bg;--fg:$fg;--muted:$muted;--card:$card;--accent:$accent;--accent-2:$accent2;--radius:18px;--line:color-mix(in srgb,var(--fg) 10%,transparent)}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth}
body{font-family:'$body_font',system-ui,sans-serif;background:var(--bg);color:var(--fg);line-height:1.6;overflow-x:hidden}
h1,h2,h3,.logo{font-family:'$heading_font',system-ui,sans-serif;letter-spacing:-.02em}
a{color:inherit;text-decoration:none}
.wrap{width:min(1120px,100% - 40px);margin-inline:auto}
nav{position:sticky;top:0;z-index:20;backdrop-filter:blur(14px);background:color-mix(in srgb,var(--bg) 78%,transparent);border-bottom:1px solid var(--line)}
nav .wrap{display:flex;align-items:center;justify-content:space-between;height:68px}
.logo{display:flex;align-items:center;gap:10px;font-weight:700;font-size:18px}
.logo i{width:30px;height:30px;border-radius:10px;background:linear-gradient(135deg,var(--accent),var(--accent-2));box-shadow:0 8px 24px -8px var(--accent)}
.links{display:flex;gap:28px;font-size:15px;color:var(--muted)}
.links a:hover,.links a:focus-visible{color:var(--fg)}
.btn{display:inline-flex;align-items:center;gap:8px;padding:13px 22px;border-radius:999px;border:0;cursor:pointer;font:600 15px/1 '$body_font',sans-serif;color:#fff;background:linear-gradient(135deg,var(--accent),var(--accent-2));box-shadow:0 14px 34px -14px var(--accent);transition:transform .2s,box-shadow .2s}
.btn:hover{transform:translateY(-2px);box-shadow:0 18px 40px -14px var(--accent)}
.btn.ghost{background:transparent;color:var(--fg);border:1px solid var(--line);box-shadow:none}
:focus-visible{outline:2px solid var(--accent-2);outline-offset:3px}
.hero{position:relative;padding:clamp(72px,12vw,140px) 0 clamp(56px,9vw,110px);overflow:hidden}
.hero .eyebrow{margin-bottom:18px}
.hero h1{font-size:clamp(40px,7vw,78px);line-height:1.04;max-width:860px}
.hero h1 span,.grad{background:linear-gradient(90deg,var(--accent),var(--accent-2));-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{font-size:clamp(17px,2.2vw,21px);color:var(--muted);max-width:640px;margin:22px 0 36px}
.actions{display:flex;flex-wrap:wrap;gap:12px}
.orb{position:absolute;border-radius:50%;filter:blur(80px);opacity:.35;z-index:-1;animation:float 14s ease-in-out infinite}
.orb.a{width:480px;height:480px;background:var(--accent);right:-140px;top:-120px}
.orb.b{width:420px;height:420px;background:var(--accent-2);left:-180px;bottom:-200px;animation-delay:-6s}
@keyframes float{50%{transform:translate(30px,40px) scale(1.08)}}
section{padding:clamp(64px,9vw,110px) 0}
.eyebrow{display:inline-block;text-transform:uppercase;letter-spacing:.16em;font-size:12px;font-weight:700;color:var(--accent)}
h2{font-size:clamp(30px,4.4vw,46px);line-height:1.1;margin:12px 0 14px}
.lead{color:var(--muted);max-width:620px}
.grid{display:grid;gap:18px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));margin-top:44px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:28px;transition:transform .3s,border-color .3s,box-shadow .3s}
.card:hover{transform:translateY(-6px);border-color:color-mix(in srgb,var(--accent) 55%,transparent);box-shadow:0 24px 50px -28px var(--accent)}
.icon{width:46px;height:46px;border-radius:14px;display:grid;place-items:center;font-size:21px;margin-bottom:18px;background:color-mix(in srgb,var(--accent) 16%,transparent)}
.card h3{font-size:19px;margin-bottom:8px}
.card p{color:var(--muted);font-size:15px}
.split{display:grid;grid-template-columns:1.1fr 1fr;gap:56px;align-items:center}
.art{aspect-ratio:4/3.2;border-radius:28px;border:1px solid var(--line);background:radial-gradient(circle at 25% 30%,color-mix(in srgb,var(--accent) 80%,transparent),transparent 55%),radial-gradient(circle at 75% 70%,color-mix(in srgb,var(--accent-2) 75%,transparent),transparent 55%),var(--card);position:relative;overflow:hidden}
.art::after{content:"";position:absolute;inset:18%;border-radius:22px;border:1px solid color-mix(in srgb,#fff 35%,transparent);backdrop-filter:blur(6px);background:color-mix(in srgb,#fff 8%,transparent)}
.highlights{display:flex;flex-wrap:wrap;gap:12px;margin-top:26px}
.highlights li{list-style:none;padding:10px 16px;border-radius:999px;border:1px solid var(--line);font-size:14px;color:var(--muted)}
.cta{border-radius:32px;padding:clamp(40px,7vw,72px) clamp(22px,5vw,56px);text-align:center;border:1px solid var(--line);background:linear-gradient(135deg,color-mix(in srgb,var(--accent) 22%,var(--card)),color-mix(in srgb,var(--accent-2) 18%,var(--card)))}
.cta p{color:var(--muted);max-width:520px;margin:0 auto}
form{display:flex;flex-wrap:wrap;gap:12px;justify-content:center;margin-top:30px}
input{min-width:min(280px,100%);padding:14px 20px;border-radius:999px;border:1px solid var(--line);background:var(--bg);color:var(--fg);font:inherit}
.note{min-height:24px;margin-top:14px;font-size:14px;color:var(--accent-2)}
footer{padding:36px 0;border-top:1px solid var(--line);color:var(--muted);font-size:14px}
footer .wrap{display:flex;flex-wrap:wrap;gap:16px;justify-content:space-between}
.reveal{opacity:0;transform:translateY(26px);transition:opacity .8s ease,transform .8s ease}
.reveal.in{opacity:1;transform:none}
@media (max-width:820px){.links{display:none}.split{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}.reveal{opacity:1;transform:none}html{scroll-behavior:auto}}
</style>
</head>
<body>
<nav aria-label="Main"><div class="wrap">
  <a class="logo" href="#top"><i aria-hidden="true"></i>$name</a>
  <div class="links">$nav_links</div>
  <a class="btn" href="#contact">$button</a>
</div></nav>
<header class="hero" id="top">
  <div class="orb a" aria-hidden="true"></div><div class="orb b" aria-hidden="true"></div>
  <div class="wrap">
    <span class="eyebrow">$eyebrow</span>
    <h1>$headline</h1>
    <p>$sub</p>
    <div class="actions"><a class="btn" href="#contact">$button</a><a class="btn ghost" href="#features">Learn more</a></div>
  </div>
</header>
<main>
<section id="features"><div class="wrap">
  <span class="eyebrow">$section_label</span>
  <h2>Why people choose <span class="grad">$name</span></h2>
  <p class="lead">$sub</p>
  <div class="grid">$cards</div>
</div></section>
<section id="about"><div class="wrap split">
  <div class="reveal">
    <span class="eyebrow">About</span>
    <h2>$about</h2>
    <p class="lead">$name started with a simple belief: $subject should feel personal, effortless and genuinely good. Everything here is designed around that idea.</p>
    <ul class="highlights">$highlights</ul>
  </div>
  <div class="art reveal" role="img" aria-label="Abstract artwork in the brand colours"></div>
</div></section>
<section id="contact"><div class="wrap">
  <div class="cta reveal">
    <h2>$cta</h2>
    <p>Leave your email and we'll get back to you within one business day.</p>
    <form id="signup">
      <label class="sr" for="email" style="position:absolute;left:-9999px">Email</label>
      <input id="email" type="email" required placeholder="you@example.com" autocomplete="email">
      <button class="btn" type="submit">$button</button>
    </form>
    <p class="note" role="status" aria-live="polite"></p>
  </div>
</div></section>
</main>
<footer><div class="wrap"><span>&copy; $year $name. All rights reserved.</span><span>$footer_links</span></div></footer>
<script>
  const observer = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) { if (entry.isIntersecting) { entry.target.classList.add('in'); observer.unobserve(entry.target); } });
  }, { threshold: 0.15 });
  document.querySelectorAll('.reveal, .card').forEach(function (el) { el.classList.add('reveal'); observer.observe(el); });
  document.getElementById('signup').addEventListener('submit', function (event) {
    event.preventDefault();
    document.querySelector('.note').textContent = "Thanks! We'll be in touch soon.";
    event.target.reset();
  });
</script>
</body>
</html>""")


def render_site(prompt: str) -> tuple[str, dict[str, Any]]:
    b = _site_brief(prompt)
    k = _KINDS[b["kind"]]
    p = b["palette"]
    fonts = sorted({b["heading_font"], b["body_font"]})
    font_url = "&family=".join(f.replace(" ", "+") + ":wght@400;500;600;700" for f in fonts)
    cards = "".join(
        f'<article class="card"><div class="icon" aria-hidden="true">{icon}</div><h3>{escape(title)}</h3><p>{escape(text)}</p></article>'
        for icon, title, text in k["features"]
    )
    highlights = "".join(f"<li>{escape(h)}</li>" for h in (k["features"][0][1], k["features"][1][1], k["features"][2][1]))
    nav_links = "".join(f'<a href="#{["features", "about", "contact", "contact"][i]}">{escape(n)}</a>' for i, n in enumerate(k["nav"][:3]))
    html = _SITE.substitute(
        name=escape(b["name"]), description=escape(k["sub"].format(subject=b["subject"])), font_url=font_url,
        heading_font=b["heading_font"], body_font=b["body_font"], nav_links=nav_links, button=escape(k["button"]),
        eyebrow=escape(k["eyebrow"]), headline=k["headline"].format(subject=escape(b["subject"])),
        sub=escape(k["sub"].format(subject=b["subject"])), section_label=escape(k["nav"][0]), cards=cards,
        about=escape(k["about"]), subject=escape(b["subject"]), highlights=highlights, cta=escape(k["cta"]),
        year=date.today().year, footer_links="Privacy · Terms · Contact", **p,
    )
    return html, b


def website_code(prompt: str) -> str:
    html, brief = render_site(prompt)
    return (
        f"Here's a responsive single-page site for **{brief['name']}** with navigation, hero, features, about and a "
        f"working sign-up form.\n\n```html\n{html}\n```"
    )


def website_edit(prompt: str, previous_html: str) -> str:
    """The simulator can apply colour, theme and headline edits for real."""
    html = previous_html
    lowered = prompt.lower()
    changes: list[str] = []
    for word, (accent, accent2) in _COLOR_WORDS.items():
        if re.search(rf"\b{word}\b", lowered):
            html = re.sub(r"--accent:[^;]+;", f"--accent:{accent};", html, count=1)
            html = re.sub(r"--accent-2:[^;]+;", f"--accent-2:{accent2};", html, count=1)
            changes.append(f"switched the accent colours to {word}")
            break
    theme = None
    if re.search(r"\b(dark|darker|night)\b", lowered):
        theme = _PALETTES[0]
    elif re.search(r"\b(light|lighter|white|bright)\b", lowered):
        theme = _PALETTES[4]
    if theme:
        for var in ("bg", "fg", "muted", "card"):
            html = re.sub(rf"--{var}:[^;]+;", f"--{var}:{theme[var]};", html, count=1)
        changes.append("switched to a " + ("dark" if theme is _PALETTES[0] else "light") + " theme")
    headline = re.search(r"(?:headline|title|heading|hero text)\s+(?:to|say|says|reads?|=|:)\s+[\"“']?(.+?)[\"”']?\s*$", prompt, re.I)
    if headline:
        html = re.sub(r"<h1>[\s\S]*?</h1>", f"<h1>{escape(headline.group(1).strip())}</h1>", html, count=1)
        changes.append("updated the hero headline")
    if not changes:
        summary = ("The simulator can only apply colour, theme and headline edits, so the page is unchanged. "
                   "Connect a live model to make any edit you describe.")
    else:
        summary = "Done: I " + ", ".join(changes) + "."
    return f"{summary}\n\n```html\n{html}\n```"


# ---------------------------------------------------------------------------
# Chat answers
# ---------------------------------------------------------------------------
def _detect_language(prompt: str) -> str:
    lowered = prompt.lower()
    for lang, pattern in [
        ("typescript", r"\btypescript|\.tsx?\b|\bts\b"), ("javascript", r"javascript|\bjs\b|node|react|express"),
        ("rust", r"\brust\b"), ("go", r"\bgolang\b|\bgo\b"), ("java", r"\bjava\b"), ("sql", r"\bsql\b|query|postgres|mysql"),
        ("bash", r"\bbash\b|shell script|powershell"), ("python", r"python|\bpy\b|pandas|django|flask|fastapi"),
    ]:
        if re.search(pattern, lowered):
            return lang
    return "python"


def _code_sample(lang: str, prompt: str) -> str:
    title = _snippet(prompt, 70).replace('"', "'").replace("*/", "")
    samples = {
        "python": f'def solve(items: list[int]) -> list[int]:\n    """Scaffold for: {title}"""\n    result = []\n    for item in items:\n        result.append(item)\n    return result\n\n\nif __name__ == "__main__":\n    print(solve([3, 1, 2]))',
        "javascript": f"// Scaffold for: {title}\nfunction solve(items) {{\n  return items.map((item) => item);\n}}\n\nconsole.log(solve([3, 1, 2]));",
        "typescript": f"// Scaffold for: {title}\nexport function solve(items: number[]): number[] {{\n  return items.map((item) => item);\n}}\n\nconsole.log(solve([3, 1, 2]));",
        "rust": f"// Scaffold for: {title}\nfn solve(items: &[i32]) -> Vec<i32> {{\n    items.to_vec()\n}}\n\nfn main() {{\n    println!(\"{{:?}}\", solve(&[3, 1, 2]));\n}}",
        "go": f"// Scaffold for: {title}\npackage main\n\nimport \"fmt\"\n\nfunc solve(items []int) []int {{\n\treturn append([]int(nil), items...)\n}}\n\nfunc main() {{\n\tfmt.Println(solve([]int{{3, 1, 2}}))\n}}",
        "java": f"// Scaffold for: {title}\nimport java.util.*;\n\npublic class Main {{\n    static List<Integer> solve(List<Integer> items) {{\n        return new ArrayList<>(items);\n    }}\n\n    public static void main(String[] args) {{\n        System.out.println(solve(List.of(3, 1, 2)));\n    }}\n}}",
        "sql": f"-- Scaffold for: {title}\nSELECT id, name, created_at\nFROM items\nORDER BY created_at DESC\nLIMIT 10;",
        "bash": f"#!/usr/bin/env bash\n# Scaffold for: {title}\nset -euo pipefail\n\nfor item in 3 1 2; do\n  echo \"$item\"\ndone",
    }
    return f"```{lang}\n{samples.get(lang, samples['python'])}\n```"


def _routing_table(meta: dict[str, Any], model: ModelSpec) -> str:
    intent = meta.get("intent", "chat")
    difficulty = meta.get("difficulty", "medium")
    reason = meta.get("reason") or model.description
    return (
        "| Step | What the engine did |\n|---|---|\n"
        f"| Classify | `{intent}` · `{difficulty}` |\n"
        f"| Route | **{model.display_name}**: {reason} |\n"
        f"| Strategy | {meta.get('strategy_label', 'single model')} |"
    )


def main_answer(prompt: str, intent: str, model: ModelSpec, meta: dict[str, Any]) -> str:
    text = prompt.strip()
    parts = [_banner(model), ""]
    if re.match(r"^\s*(hi|hello|hey|yo|hola|namaste|good (morning|afternoon|evening))\b", text, re.I) and len(text) < 40:
        parts += [
            "Hey! 👋 I'm the assistant behind this engine. Every message you send is classified, scored against every "
            "connected model, and sent to the best one (or a whole team of them).",
            "",
            "**Things to try right now:**",
            "- *Build me a portfolio website for a photographer* runs a 4-model build team with live preview",
            "- *Write a Python function that removes duplicates from a list* routes to the strongest coder",
            "- Switch on **Team mode** to fuse drafts from several models into one answer",
            "- Type `/compare` to watch models answer side by side",
        ]
        return "\n".join(parts)

    parts += [f"**Your request:** “{_snippet(text)}”", "", _routing_table(meta, model), ""]
    if intent in ("code", "debug"):
        lang = _detect_language(text)
        parts += [
            "A live model would return a complete, working solution here. This simulator returns a runnable scaffold "
            f"in **{lang}** so you can see code blocks, copy buttons and syntax highlighting in action:",
            "",
            _code_sample(lang, text),
        ]
        if intent == "debug":
            parts += ["", "For debugging, live models are asked for: **root cause → fix → corrected code → how to prevent it**."]
    elif intent == "translation":
        parts += ["Translation requests route to the model with the best multilingual score; a live model returns the translated text first, then short notes."]
    elif intent in ("research", "data_analysis"):
        parts += [
            "The simulator doesn't make up facts, numbers or sources. With a live model connected you'll get:",
            "",
            "1. A direct answer up front",
            "2. The method or reasoning behind it",
            "3. Citations when a search-capable provider (e.g. Perplexity) is connected",
        ]
    elif intent == "document":
        parts += [
            "Writing tasks route to the model with the best writing score. A live model returns polished, ready-to-use "
            "text in the tone and length you ask for.",
        ]
    else:
        parts += [
            "Connect a provider and you'll get a full answer here, from whichever model scores best for this request.",
        ]
    parts += ["", "**Connect a model:** paste a key into `.env` (for example `OPENAI_API_KEY=...`); the engine picks it up within seconds, no restart needed."]
    return "\n".join(parts)


def draft(prompt: str, intent: str, model: ModelSpec) -> str:
    angle = random.Random(_seed(prompt + model.id)).choice(
        ["start from first principles", "lead with a concrete example", "focus on trade-offs", "prioritise the quickest path"]
    )
    return f"[{model.display_name} draft] For “{_snippet(prompt, 80)}”, this draft would {angle}."


def synthesize(prompt: str, intent: str, model: ModelSpec, meta: dict[str, Any]) -> str:
    drafters = meta.get("drafters") or []
    lead = (
        f"**Team mode:** {len(drafters)} models drafted in parallel ({', '.join(drafters)}), then "
        f"*{model.display_name}* merged the strongest points into the answer below.\n\n"
        if drafters else ""
    )
    return lead + main_answer(prompt, intent, model, meta)


def enhance(prompt: str) -> str:
    text = re.sub(r"\s+", " ", prompt).strip().rstrip(".")
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    lowered = text.lower()
    if re.search(r"website|landing page|site\b|web page", lowered):
        extra = ["Sections: navigation, hero with a clear call to action, features, about, contact form, footer",
                 "Style: modern, responsive (mobile-first), accessible, subtle scroll animations",
                 "Output: one self-contained HTML file with inline CSS and JS"]
    elif re.search(r"code|function|script|bug|error|api|python|javascript", lowered):
        extra = ["Include: complete runnable code with comments and type hints where useful",
                 "Handle edge cases and invalid input",
                 "Finish with a short example of how to run or test it"]
    else:
        extra = ["Start with a direct answer, then supporting detail",
                 "Use headings and bullet points where they help",
                 "Keep it accurate; say so if something is uncertain"]
    return f"{text}.\n\n" + "\n".join(f"- {line}" for line in extra)


_BLOCK_KEYWORD = re.compile(r"^\s*(def|class|if|elif|else|for|while|try|except|finally|with|async def)\b")


def repair_code(meta: dict[str, Any]) -> str:
    """Simulated syntax fix (the simulator can't reason): add missing colons, close open brackets,
    drop trailing commas in JSON. Real models do the actual repairing."""
    lang = str(meta.get("lang") or "python")
    code = str(meta.get("code") or "")
    if lang == "json":
        fixed = re.sub(r",(\s*[}\]])", r"\1", code)
        if '"' not in fixed:
            fixed = fixed.replace("'", '"')
    else:
        lines = []
        for line in code.splitlines():
            stripped = line.rstrip()
            if _BLOCK_KEYWORD.match(stripped) and not stripped.endswith((":", ",", "(", "\\")):
                stripped += ":"
            lines.append(stripped)
        fixed = "\n".join(lines)
        closers: list[str] = []
        for ch in fixed:  # ignores strings and comments: good enough for a simulator
            if ch in "([{":
                closers.append({"(": ")", "[": "]", "{": "}"}[ch])
            elif ch in ")]}" and closers and closers[-1] == ch:
                closers.pop()
        fixed += "".join(reversed(closers))
    return f"```{lang}\n{fixed}\n```"


def respond(model: ModelSpec, req: GenerateRequest) -> str:
    meta = req.metadata or {}
    prompt = str(meta.get("prompt") or last_user_text(req))
    role = req.role
    if role == "planner":
        return website_plan(prompt)
    if role == "copywriter":
        return website_copy(prompt)
    if role == "designer":
        return website_design(prompt)
    if role == "coder":
        return website_code(prompt)
    if role == "editor":
        return website_edit(prompt, str(meta.get("previous_html") or ""))
    if role in ("reviewer", "verifier"):
        return json.dumps({"ok": True, "issues": []})
    if role == "enhancer":
        return enhance(prompt)
    if role == "classifier":
        return json.dumps({"intent": req.intent, "difficulty": req.difficulty})
    if role.startswith("draft"):
        return draft(prompt, req.intent, model)
    if role == "synthesizer":
        return synthesize(prompt, req.intent, model, meta)
    if role == "repair":
        return repair_code(meta)
    if role == "vision":
        return vision_notes(meta)
    answer = main_answer(prompt, req.intent, model, meta)
    if meta.get("images") and role == "main":
        answer += "\n\n" + _images_seen(meta)
    if meta.get("tools") and role == "main":
        answer += "\n\n" + _tools_seen(meta, last_user_text(req))
    return answer


_TOOL_NAMES = {"calculator": "Calculator", "clock": "Date & time", "web_page": "Read links", "web_search": "Web search"}


def _tools_seen(meta: dict[str, Any], content: str) -> str:
    """Simulators can't reason over tool results, but they can show that the results reached them."""
    names = ", ".join(_TOOL_NAMES.get(t, t) for t in meta.get("tools") or [])
    lines = [f"> 🔌 Plugins ran before this answer: {names}."]
    calc = re.search(r'<tool_result name="calculator">\n[^\n]*\n([\s\S]*?)\n</tool_result>', content)
    if calc:
        lines.append(">\n> " + "\n> ".join(f"`{line}`" for line in calc.group(1).splitlines()[:3]))
    for source in (meta.get("sources") or [])[:3]:
        lines.append(f"> [{source.get('n')}] {source.get('title')}")
    lines.append("> A real model would answer using these results.")
    return "\n".join(lines)


def _image_label(index: int, image: dict[str, Any]) -> str:
    size = f"{image.get('width')}×{image.get('height')} px" if image.get("width") else "size unknown"
    return f"Image {index} ({image.get('name') or 'image'}, {size})"


def vision_notes(meta: dict[str, Any]) -> str:
    images = meta.get("images") or []
    if not images:
        return "No image was attached."
    return "\n".join(f"{_image_label(i, img)}: [simulated description: a real vision model would transcribe the text "
                     "and describe what the image shows here]" for i, img in enumerate(images, 1))


def _images_seen(meta: dict[str, Any]) -> str:
    images = meta.get("images") or []
    names = "; ".join(_image_label(i, img) for i, img in enumerate(images, 1))
    return (f"> 🖼️ The image reached the engine: {names}. Simulators can't actually look at pictures. Connect a "
            "vision model (Anthropic, OpenAI or Gemini) and this same request is answered by a model that reads it.")


def svg_art(prompt: str) -> str:
    """Abstract generative artwork used by the simulated image model."""
    rnd = random.Random(_seed(prompt))
    palette = rnd.choice(_PALETTES)
    colors = [palette["accent"], palette["accent2"], "#22d3ee", "#f472b6", "#a78bfa", "#facc15"]
    rnd.shuffle(colors)
    blobs = "".join(
        f'<circle cx="{rnd.randint(80, 944)}" cy="{rnd.randint(80, 944)}" r="{rnd.randint(140, 360)}" fill="{colors[i % len(colors)]}" opacity="{rnd.uniform(0.45, 0.85):.2f}"/>'
        for i in range(7)
    )
    waves = "".join(
        f'<path d="M0 {y} C 256 {y - rnd.randint(60, 160)}, 768 {y + rnd.randint(60, 160)}, 1024 {y}" stroke="#ffffff" stroke-opacity="0.18" stroke-width="{rnd.randint(2, 6)}" fill="none"/>'
        for y in range(180, 1000, 140)
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">'
        f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{palette["bg"]}"/>'
        f'<stop offset="1" stop-color="{palette["card"]}"/></linearGradient>'
        '<filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="70"/></filter></defs>'
        f'<rect width="1024" height="1024" fill="url(#bg)"/><g filter="url(#blur)">{blobs}</g>{waves}'
        "</svg>"
    )
