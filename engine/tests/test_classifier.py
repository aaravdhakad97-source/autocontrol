"""Intent / difficulty classification and site-edit detection."""
from __future__ import annotations

import pytest

from app.engine.classifier import classify, is_site_edit, parse_slash


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("Build me a website for my bakery called Crumbs", "website_build"),
        ("make a landing page for a yoga studio", "website_build"),
        ("Write a Python function that removes duplicates from a list", "code"),
        ("TypeError: Cannot read properties of undefined (reading 'map') - how do I fix this?", "debug"),
        ("Translate 'good morning, how are you' into Spanish", "translation"),
        ("Draw an image of a cat astronaut floating in space", "image"),
        ("Write a cover letter for a junior data analyst job", "document"),
        ("Summarize this article in five bullet points", "document"),
        ("What are the latest trends in battery research this year? Cite sources.", "research"),
        ("Analyze this CSV dataset and find the correlation between price and rating", "data_analysis"),
        ("why is the sky blue", "chat"),
    ],
)
def test_intents(text: str, intent: str):
    assert classify(text).intent == intent


def test_greeting_is_easy_chat():
    c = classify("hi!")
    assert (c.intent, c.difficulty) == ("chat", "easy")


def test_complex_request_is_hard():
    text = ("Design a production-ready, scalable multi-tenant architecture with authentication, payments and "
            "real-time dashboards. Explain the security model in depth.")
    assert classify(text).difficulty == "hard"


def test_explicit_mode_wins():
    c = classify("a cozy cabin in the woods", mode="image")
    assert c.intent == "image" and c.method == "explicit" and c.confidence == 1.0


def test_slash_commands():
    assert parse_slash("/code reverse a string in Go") == ("code", "reverse a string in Go")
    assert parse_slash("/compare which is faster") == ("compare", "which is faster")
    assert parse_slash("/unknown hello") == (None, "/unknown hello")
    assert parse_slash("no command") == (None, "no command")


def test_data_file_attachment_signals_analysis():
    c = classify("what stands out here?", attachments=[{"name": "sales.csv", "content": "a,b\n1,2"}])
    assert c.intent == "data_analysis"


def test_site_edit_detection():
    assert is_site_edit("make it blue", True)
    assert is_site_edit("add a pricing section below the features", True)
    assert not is_site_edit("make it blue", False)  # nothing to edit yet
    assert not is_site_edit("add 2 and 3", True)  # not about the site
    assert not is_site_edit("build another website for my gym", True)  # a new site


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("build a fitness app for me that reminder me and also help in my workouts", "website_build"),
        ("don't give me code just make it and show me dahsboard or generated app", "website_build"),
        ("make me a habit tracker", "website_build"),
        ("create an expense tracker dashboard", "website_build"),
        ("build a snake game", "website_build"),
        ("make a pygame snake game", "code"),
        ("build a discord bot that plays music", "code"),
        ("write a flask app with login", "code"),
        ("which app is best for learning spanish?", "chat"),
        ("give me an app idea for students", "chat"),
        ("how do I make an app for my shop?", "chat"),
        ("write a blog post about fitness apps", "document"),
    ],
)
def test_app_requests_are_built_not_described(text: str, intent: str):
    """'Build a fitness app' should open the builder with a live preview, not get a chat answer full of code."""
    assert classify(text).intent == intent


def test_an_app_build_gets_app_instructions_not_a_landing_page():
    from app.engine import prompts

    assert "working app, not a website" in prompts.team_brief("build a fitness app with workout reminders")
    assert "working app, not a website" not in prompts.team_brief("build a landing page for my bakery")

def test_a_blank_app_is_caught_before_delivery():
    """The script fills screens the page never has: that throws and the preview stays empty."""
    from app.engine import site

    broken = ('<main id="main"><!-- screens injected here --></main><script>const $=s=>document.querySelector(s);'
              "$('#screen-dashboard').innerHTML='x'; document.getElementById('workout-list');</script>")
    assert site.missing_elements(broken) == ["screen-dashboard", "workout-list"]
    assert any("no element in the page has that id" in issue for issue in site.static_review(broken))
    working = ('<section id="screen-dashboard"></section><ul id="workout-list"></ul><script>'
               "const p=document.createElement('p'); p.id='toast'; document.querySelector('#toast');"
               "document.getElementById('screen-dashboard'); document.getElementById('workout-list');</script>")
    assert site.missing_elements(working) == []


def test_an_app_gets_ui_craft_not_landing_page_advice():
    from app.engine import skills

    app = [s["slug"] for s in skills.pick("build a fitness app with workout reminders", "website_build", [], set())]
    assert "landing-page" not in app and "frontend-design" in app
    assert "landing-page" in [s["slug"] for s in skills.pick("build a website for my bakery", "website_build", [], set())]

def test_an_object_used_before_it_exists_is_caught():
    from app.engine import site

    late = "<div id='x'></div><script>\nconst data = {};\napp.save = () => 1;\nwindow.app = {};\n</script>"
    assert site.undefined_objects(late) == ["app"]
    never = "<button onclick=\"ui.open()\">Open</button><script>\nconst data = {};\n</script>"
    assert site.undefined_objects(never) == ["ui"]
    fine = ("<div id='panel'></div><script>\nconst app = {};\napp.save = () => 1;\n"
            "document.querySelectorAll('li').forEach(el => {\n  el.style.color = 'red';\n});\n"
            "function render(list) {\n  list.items = [];\n}\nstart.go();\nfunction start() {}\npanel.hidden = true;\n</script>")
    assert site.undefined_objects(fine) == []