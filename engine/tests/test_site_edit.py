"""Changing a website: only the parts that change, and nothing gets lost."""
from __future__ import annotations

from app.engine import site

PAGE = """<!DOCTYPE html>
<html><head><style>
:root { --bg: #fff; --ink: #111; }
</style></head><body>
<section id="hero"><h1>Hi</h1></section>
<section id="process"><p>One</p></section>
<section id="faq"><p>Two</p></section>
<section id="visit"><p>Three</p></section>
</body></html>"""


def test_edits_change_only_what_they_name():
    reply = ("Made it green.\n```edits\n<<<<<<< FIND\n:root { --bg: #fff; --ink: #111; }\n=======\n:root { --bg: #0b3d2e; --ink: #fff; }\n"
             ">>>>>>> END\n<<<<<<< FIND\n<section   id=\"visit\">\n=======\n<section id=\"hours\"><p>9 to 5</p></section>\n<section id=\"visit\">\n>>>>>>> END\n```")
    html, done, failed = site.apply_edits(PAGE, reply)
    assert (done, failed) == (2, 0)
    assert "#0b3d2e" in html and html.index('id="hours"') < html.index('id="visit"') and 'id="faq"' in html
    assert len(html) - len(PAGE) < 60


def test_edits_that_dont_fit_one_place_are_refused():
    twice = "<<<<<<< FIND\n</section>\n=======\n</div>\n>>>>>>> END"
    missing = "<<<<<<< FIND\n<nav>\n=======\n<nav class=\"x\">\n>>>>>>> END"
    assert site.apply_edits(PAGE, twice + "\n" + missing) == (PAGE, 0, 2)
    assert site.apply_edits(PAGE, "```html\n" + PAGE + "\n```") == (PAGE, 0, 0)


def test_sections_a_rewrite_lost_come_back_unless_asked():
    lost = PAGE.replace('<section id="process"><p>One</p></section>\n', "").replace('<section id="faq"><p>Two</p></section>\n', "")
    html, back = site.keep_sections(PAGE, lost, "Make the background dark green and add opening hours")
    assert back == ["process", "faq"]
    assert html.index('id="hero"') < html.index('id="process"') < html.index('id="faq"') < html.index('id="visit"')
    assert site.keep_sections(PAGE, lost, "remove the questions and the process") == (lost, [])
    assert site.keep_sections(PAGE, PAGE, "make it green") == (PAGE, [])