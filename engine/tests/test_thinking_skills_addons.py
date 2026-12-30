"""Thinking tags, skills, GitHub repos, apps (MCP), website design direction and the agent's app tag."""
from __future__ import annotations

import pytest

from app import github, mcp
from app.agent import protocol
from app.engine import design, skills, understand
from app.engine.classifier import parse_slash
from app.engine.thinking import ThinkSplitter, wants_think_first
from app.providers.base import ModelSpec

from test_projects_signin import parse_sse, signup, spy_on_models


# ------------------------------------------------------------------ thinking
def run_splitter(chunks: list[str]) -> tuple[str, str]:
    s = ThinkSplitter()
    thought, answer = "", ""
    for c in chunks:
        t, a = s.feed(c)
        thought, answer = thought + t, answer + a
    t, a = s.flush()
    return thought + t, answer + a


def test_think_block_is_split_out_even_across_chunks():
    thought, answer = run_splitter(["  <thi", "nking>plan: add ", "tests</thin", "king>\n\nHere is the answer."])
    assert thought == "plan: add tests" and answer == "Here is the answer."


def test_text_without_a_leading_tag_is_untouched():
    thought, answer = run_splitter(["Use `<think>` tags ", "like <think>this</think>."])
    assert thought == "" and answer == "Use `<think>` tags like <think>this</think>."


def test_unclosed_think_becomes_the_answer():
    thought, answer = run_splitter(["<think>only this"])
    assert "only this" in answer


def test_think_first_only_for_models_without_native_reasoning():
    plain = ModelSpec(id="x/plain", provider_id="x", api_name="plain", display_name="Plain", quality={},
                      capabilities=frozenset({"text", "code"}))
    native = ModelSpec(id="x/r1", provider_id="x", api_name="r1", display_name="R1", quality={},
                       capabilities=frozenset({"text", "reasoning"}))
    assert wants_think_first(plain, "main", "code", "hard")
    assert wants_think_first(plain, "main", "debug", "medium")
    assert not wants_think_first(plain, "main", "chat", "easy")
    assert not wants_think_first(native, "main", "code", "hard")
    assert not wants_think_first(plain, "planner", "code", "hard")


# ------------------------------------------------------------------ skills
def test_skills_match_the_request_and_can_be_called_by_name():
    picked = skills.pick("I get a TypeError: undefined is not a function when I click save", "debug", [], set())
    assert picked and picked[0]["slug"] == "debugging"
    forced = skills.pick("/resume make mine better", "document", [], set(), "resume")
    assert forced[0]["slug"] == "resume"
    assert skills.pick("hi there", "chat", [], set()) == []
    assert not any(s["slug"] == "debugging" for s in skills.pick("crash on start", "debug", [], {"debugging"}))
    own = [{"slug": "brand-voice", "name": "Acme brand voice", "description": "Write marketing copy in the Acme brand voice",
            "instructions": "Short sentences.", "enabled": True}]
    assert any(s["slug"] == "brand-voice" for s in skills.pick("write marketing copy for the acme launch", "document", own, set()))


def test_skill_md_parsing_and_slash_commands():
    parsed = skills.parse_skill_md("---\nname: pdf-tools\ndescription: Work with PDFs\n---\n# PDF\nUse pypdf.")
    assert parsed == {"name": "pdf-tools", "description": "Work with PDFs", "instructions": "# PDF\nUse pypdf."}
    assert parse_slash("/code-review this")[0] is None  # a skill, not the /code mode
    assert parse_slash("/code write a parser") == ("code", "write a parser")


async def test_skills_api_and_skill_reaches_the_model(client, monkeypatch, fresh_health):
    await signup(client, "skills@example.com")
    listing = (await client.get("/skills")).json()
    assert len(listing["builtin"]) >= 10 and listing["custom"] == []
    r = await client.post("/skills", json={"name": "Pirate voice", "description": "Answer in a pirate voice for pirate questions",
                                           "instructions": "Always answer like a friendly pirate, arr."})
    assert r.status_code == 200, r.text
    slug = r.json()["skill"]["slug"]
    seen = spy_on_models(monkeypatch)
    chat = await client.post("/chat", json={"message": f"/{slug} what is the capital of France?"})
    assert chat.status_code == 200, chat.text
    assert any("Always answer like a friendly pirate" in system for system, _ in seen)
    done = next(d for n, d in parse_sse(chat.text) if n == "done")
    assert done["meta"]["skills"] == ["Pirate voice"]
    off = await client.put("/skills/builtin/debugging", json={"enabled": False})
    assert off.status_code == 200
    assert not next(s for s in (await client.get("/skills")).json()["builtin"] if s["slug"] == "debugging")["enabled"]


async def test_guests_cannot_create_skills_repos_or_apps(client):
    client.cookies.clear()
    await client.post("/chat", json={"message": "hi"})  # becomes a guest
    for path, body in (("/skills", {"name": "Xx", "description": "a description here", "instructions": "x" * 30}),
                       ("/repos", {"url": "octocat/hello-world"}),
                       ("/apps", {"name": "Notes", "url": "https://example.com/mcp"})):
        assert (await client.post(path, json=body)).status_code in (401, 403)


# ------------------------------------------------------------------ GitHub
def test_repo_references_and_file_picking():
    assert github.parse_repo("https://github.com/vercel/next.js/tree/canary") == ("vercel", "next.js", "canary")
    assert github.parse_repo("octocat/Hello-World") == ("octocat", "Hello-World", None)
    for bad in ("../etc", "https://gitlab.com/a/b", "a/b/c", "x/.."):
        with pytest.raises(github.GitHubError):
            github.parse_repo(bad)
    files = [["README.md", 100], ["src/auth/login.py", 900], ["src/db.py", 500], ["docs/intro.md", 200]]
    assert github.pick_files(files, "why does login.py fail when the password is wrong?")[0] == "src/auth/login.py"
    with pytest.raises(github.GitHubError):
        github.skill_raw_url("https://example.com/SKILL.md")


async def test_connected_repo_is_read_for_a_message(client, monkeypatch, fresh_health):
    await signup(client, "repos@example.com")

    async def fake_repo(http, owner, repo, branch):
        return {"owner": owner, "repo": repo, "branch": "main", "description": "Demo", "language": "Python", "stars": 3,
                "files": [["README.md", 50], ["app/server.py", 200]], "readme": "# Demo app"}

    async def fake_file(http, owner, repo, branch, path):
        return "def handler():\n    return 'unique-marker-42'\n"

    monkeypatch.setattr(github, "fetch_repo", fake_repo)
    monkeypatch.setattr(github, "read_file", fake_file)
    r = await client.post("/repos", json={"url": "https://github.com/acme/demo"})
    assert r.status_code == 200, r.text
    repo_id = r.json()["repo"]["id"]
    assert (await client.post("/repos", json={"url": "acme/demo"})).status_code == 400  # already connected
    seen = spy_on_models(monkeypatch)
    chat = await client.post("/chat", json={"message": "What does server.py return?", "repo_ids": [repo_id]})
    assert chat.status_code == 200, chat.text
    assert any('<repository name="acme/demo"' in user and "unique-marker-42" in user for _, user in seen)


# ------------------------------------------------------------------ apps (MCP)
async def test_apps_connect_list_and_hide_the_token(client, monkeypatch):
    await signup(client, "apps@example.com")

    async def fake_tools(url, token):
        assert token == "secret-token-123"
        return [{"name": "search", "description": "Search notes", "schema": {"properties": {"q": {"type": "string"}},
                                                                            "required": ["q"]}}]

    monkeypatch.setattr(mcp, "list_tools", fake_tools)
    r = await client.post("/apps", json={"name": "My Notes", "url": "https://notes.example.com/mcp", "token": "secret-token-123"})
    assert r.status_code == 200, r.text
    app = r.json()["app"]
    assert app["slug"] == "my_notes" and app["has_token"] and app["tools"][0]["name"] == "search"
    assert "secret-token-123" not in (await client.get("/apps")).text
    assert mcp.schema_hint({"properties": {"q": {"type": "string"}}, "required": ["q"]}) == "{q*: string}"


async def test_app_urls_must_be_public_https():
    for url in ("http://example.com/mcp", "https://localhost/mcp", "https://127.0.0.1/mcp", "https://10.0.0.5/mcp"):
        with pytest.raises(mcp.McpError):
            await mcp.list_tools(url, None)


def test_agent_app_tag_is_parsed():
    narration, calls = protocol.parse('Let me look.\n<app tool="notes.search">{"q": "roadmap"}</app>')
    assert narration == "Let me look." and calls[0].tool == "app"
    assert calls[0].arg == "notes.search" and calls[0].body == '{"q": "roadmap"}'


# ------------------------------------------------------------------ website design
def test_art_direction_fits_the_business_and_flat_pages_score_low():
    assert design.pick("build a website for my bakery in Pune").key == "warm-craft"
    assert design.pick("landing page for a developer API platform").key == "dark-tech"
    flat = "<!DOCTYPE html><html><head><title>x</title></head><body><h1>Hi</h1><p>Text</p></body></html>"
    score, missing = design.richness(flat)
    assert score <= 2 and any("responsive breakpoints" in m for m in missing)
    assert "No photo library" in design.images_rule([])
    assert "images.pexels.com" in design.images_rule([{"url": "https://images.pexels.com/1.jpg", "alt": "bread",
                                                        "credit": "A / Pexels"}])


def test_understand_brief_parsing():
    data = understand.parse('Sure! {"intent": "code", "goal": "Fix the login bug", "deliverable": "patched function", '
                            '"must": ["keep the API"], "assumptions": [], "language": "English"}')
    assert data is not None and data["intent"] == "code"
    text = understand.brief_text(data)
    assert "Goal: Fix the login bug" in text and "1. keep the API" in text
    assert understand.parse("no json here") is None
