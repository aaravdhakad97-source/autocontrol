"""Speed + accuracy: automatic Team mode for hard questions, and the code check that repairs code which doesn't parse."""
from __future__ import annotations

import json

from sqlalchemy import update

from app.db import SessionLocal
from app.engine import codecheck
from app.models import User
from app.plans import credits_for
from app.providers import mock_content

HARD = "Write a scalable, production-ready, distributed rate limiter in Python with concurrency safety."


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.split("\n\n"):
        name = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            out.append((name, data))
    return out


def done_of(events: list[tuple[str, dict]]) -> dict:
    return next(data for name, data in events if name == "done")


async def signup(client, email: str, plan: str = "free", credits: int | None = None) -> dict:
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery"})
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    values: dict = {"plan_id": plan}
    if credits is not None:
        values["credits"] = credits
    async with SessionLocal() as session:
        await session.execute(update(User).where(User.id == user["id"]).values(**values))
        await session.commit()
    return user


# ------------------------------------------------------------------ the checker itself
def test_finds_python_and_json_blocks_that_dont_parse():
    answer = (
        "Here you go:\n\n```python\ndef add(a, b)\n    return a + b\n```\n\n"
        "Config:\n\n```json\n{\"a\": 1,}\n```\n\nAnd a fine one:\n\n```py\nprint('ok')\n```\n"
    )
    broken = codecheck.find_broken(answer)
    assert [b.lang for b in broken] == ["python", "json"]
    assert broken[0].error.startswith("line 1:")
    assert answer[broken[0].start:broken[0].end] == "def add(a, b)\n    return a + b"
    assert codecheck.checkable(answer) == 3


def test_leaves_snippets_that_are_not_programs_alone():
    for block in (
        "```python\n>>> 1 +\n```",  # a REPL transcript
        "```python\n%pip install requests\nimport requests\n```",  # notebook magic
        "```python\npip install requests\npython main.py\n```",  # shell commands under a python label
        "```json\n{\n  // comment\n  \"a\": 1\n}\n```",  # JSON with comments
        "```json\n{\"items\": [1, 2, ...]}\n```",  # an abbreviated example
        "```json\n{\"a\": 1}\n{\"a\": 2}\n```",  # JSON lines
        "```javascript\nfunction (\n```",  # a language we don't check
        "```python\n    if x:\n        y = 1\n```",  # indented snippet: dedented before parsing
    ):
        assert codecheck.find_broken(block) == [], block


def test_python_that_looks_like_shell_is_still_checked():
    assert codecheck.find_broken("```python\nset = {1, 2\n```")  # `set = ...` is Python, not a shell command


def test_fence_has_to_close_on_its_own_line():
    answer = "```python\nx = '```'\ny = (\n```"
    broken = codecheck.find_broken(answer)
    assert len(broken) == 1 and "x = '```'" in broken[0].code


def test_accepts_only_fixes_that_parse_and_look_like_edits():
    block = codecheck.find_broken("```python\ndef add(a, b)\n    total = a + b\n    return total\n```")[0]
    assert codecheck.accept_fix(block, "def add(a, b):\n    total = a + b\n    return total\n") == \
        "def add(a, b):\n    total = a + b\n    return total"
    assert codecheck.accept_fix(block, "def add(a, b)\n    return a + b") is None  # still broken
    assert codecheck.accept_fix(block, "pass") is None  # a stub, not a fix
    assert codecheck.accept_fix(block, None) is None


def test_fix_keeps_the_blocks_indentation():
    answer = "1. Step one:\n\n   ```python\n   if x\n       y = 1\n   ```\n"
    block = codecheck.find_broken(answer)[0]
    fixed = codecheck.accept_fix(block, "if x:\n    y = 1")
    assert fixed == "   if x:\n       y = 1"
    assert codecheck.splice(answer, [(block, fixed)]) == "1. Step one:\n\n   ```python\n   if x:\n       y = 1\n   ```\n"


def test_splice_replaces_each_block_in_place():
    answer = "a\n```python\nif x\n    pass\n```\nb\n```json\n{'k': 1}\n```\nc"
    blocks = codecheck.find_broken(answer)
    out = codecheck.splice(answer, [(blocks[0], "if x:\n    pass"), (blocks[1], '{"k": 1}')])
    assert out == 'a\n```python\nif x:\n    pass\n```\nb\n```json\n{"k": 1}\n```\nc'


def test_extract_fix_takes_the_first_matching_block():
    text = "Fixed:\n```python\nx = 1\n```\n```bash\nls\n```"
    assert codecheck.extract_fix(text, "python") == "x = 1"
    assert codecheck.extract_fix("no code here", "python") is None


def test_simulated_repair_closes_brackets_and_adds_colons():
    out = mock_content.repair_code({"lang": "python", "code": "def f(x)\n    return max(x, 1"})
    assert codecheck.extract_fix(out, "python") == "def f(x):\n    return max(x, 1)"
    out = mock_content.repair_code({"lang": "json", "code": "{'a': [1, 2,],}"})
    assert json.loads(codecheck.extract_fix(out, "json")) == {"a": [1, 2]}


# ------------------------------------------------------------------ through the chat
async def test_chat_repairs_code_that_doesnt_parse(client, monkeypatch, fresh_health):
    monkeypatch.setattr(mock_content, "main_answer",
                        lambda *a, **k: "Use this:\n\n```python\ndef greet(name)\n    return f'hi {name}'\n```\n")
    await signup(client, "repair@example.com")
    r = await client.post("/chat", json={"message": "write a python greet function", "mode": "code"})
    assert r.status_code == 200, r.text
    events = parse_sse(r.text)
    done = done_of(events)
    assert "def greet(name):" in done["content"]
    check = done["meta"]["code_check"]
    assert check["checked"] == 1 and check["broken"] == 1 and check["fixed"] == 1 and check["model"]
    assert any(name == "replace" and "def greet(name):" in data["text"] for name, data in events)
    saved = (await client.get(f"/conversations/{done['conversation_id']}")).json()
    assert "def greet(name):" in saved["messages"][-1]["content"]


async def test_code_that_parses_is_just_marked_checked(client, monkeypatch, fresh_health):
    monkeypatch.setattr(mock_content, "main_answer", lambda *a, **k: "```python\nprint('hello')\n```")
    await signup(client, "clean@example.com")
    r = await client.post("/chat", json={"message": "print hello in python", "mode": "code"})
    done = done_of(parse_sse(r.text))
    assert done["meta"]["code_check"] == {"checked": 1, "broken": 0, "fixed": 0}
    assert not any(name == "replace" for name, _ in parse_sse(r.text))


async def test_code_check_can_be_switched_off(client, monkeypatch, override, fresh_health):
    override("code_check", False)
    monkeypatch.setattr(mock_content, "main_answer", lambda *a, **k: "```python\ndef broken(\n```")
    await signup(client, "nocheck@example.com")
    r = await client.post("/chat", json={"message": "write code", "mode": "code"})
    done = done_of(parse_sse(r.text))
    assert "code_check" not in done["meta"] and "def broken(" in done["content"]


# ------------------------------------------------------------------ automatic Team mode
async def test_hard_questions_get_a_team_on_paid_plans(client, fresh_health):
    await signup(client, "auto-team@example.com", plan="pro")
    r = await client.post("/chat", json={"message": HARD, "mode": "code"})
    assert r.status_code == 200, r.text
    meta = done_of(parse_sse(r.text))["meta"]
    assert meta["strategy"] == "fusion" and meta["auto_team"] is True
    assert len([t for t in meta["team"] if t["role"] == "drafter"]) >= 2
    assert any("worked on it together" in n for n in meta["notes"])


async def test_easy_questions_stay_with_one_model(client, fresh_health):
    await signup(client, "auto-team-easy@example.com", plan="pro")
    r = await client.post("/chat", json={"message": "what is a python list?"})
    meta = done_of(parse_sse(r.text))["meta"]
    assert meta["strategy"] == "single" and "auto_team" not in meta


async def test_users_can_switch_auto_team_off(client, fresh_health):
    await signup(client, "auto-team-off@example.com", plan="pro")
    me = (await client.get("/auth/me")).json()["user"]
    assert me["auto_team"] is True and me["auto_team_available"] is True
    r = await client.put("/auth/prefs", json={"auto_team": False})
    assert r.status_code == 200 and r.json()["user"]["auto_team"] is False
    r = await client.post("/chat", json={"message": HARD, "mode": "code"})
    assert done_of(parse_sse(r.text))["meta"]["strategy"] == "single"


async def test_no_auto_team_for_free_plans_picked_models_or_voice(client, fresh_health):
    await signup(client, "auto-team-free@example.com")
    assert (await client.get("/auth/me")).json()["user"]["auto_team_available"] is False
    r = await client.post("/chat", json={"message": HARD, "mode": "code"})
    assert done_of(parse_sse(r.text))["meta"]["strategy"] == "single"

    await signup(client, "auto-team-pinned@example.com", plan="pro")
    models = (await client.get("/engine/models")).json()["models"]
    r = await client.post("/chat", json={"message": HARD, "mode": "code", "model": models[0]["id"]})
    assert done_of(parse_sse(r.text))["meta"]["strategy"] == "single"
    r = await client.post("/chat", json={"message": HARD, "mode": "code", "voice": True})
    assert done_of(parse_sse(r.text))["meta"]["strategy"] == "single"


async def test_auto_team_falls_back_when_credits_are_short(client, fresh_health):
    short = credits_for(0.0, "code", "fusion") - 1
    assert credits_for(0.0, "code", "single") <= short
    await signup(client, "auto-team-short@example.com", plan="pro", credits=short)
    r = await client.post("/chat", json={"message": HARD, "mode": "code"})
    assert r.status_code == 200, r.text
    assert done_of(parse_sse(r.text))["meta"]["strategy"] == "single"


async def test_auto_team_can_be_switched_off_for_everyone(client, override, fresh_health):
    override("auto_team", "off")
    await signup(client, "auto-team-server-off@example.com", plan="pro")
    assert (await client.get("/auth/me")).json()["user"]["auto_team_available"] is False
    r = await client.post("/chat", json={"message": HARD, "mode": "code"})
    assert done_of(parse_sse(r.text))["meta"]["strategy"] == "single"
