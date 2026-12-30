"""Agent mode: tool tags, the sandboxes (demo and E2B), the usage-policy guard, the loop and the Files API."""
from __future__ import annotations

import json

import pytest

from app.agent import protocol
from app.agent import sandbox as sb
from app.engine.executor import ExecResult, Executor
from app.providers.base import Usage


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


async def signup(client, email: str) -> dict:
    client.cookies.clear()
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery", "name": "A"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def demo_sandbox(monkeypatch, override):
    """Demo sandboxes only: a developer's real E2B key in .env must never be used by the tests."""
    monkeypatch.setattr(sb, "e2b_key", lambda: "")
    override("sandbox_mode", "auto")
    sb.sandboxes._slots.clear()
    yield
    sb.sandboxes._slots.clear()


# ------------------------------------------------------------------ tool tags
def test_tags_become_tool_calls_and_the_rest_is_narration():
    text = ("I'll create the file, then check it.\n<run>ls -la</run>\n"
            '<write path="src/a.py">\n```python\nprint(1)\n```\n</write>\n'
            "<read path='src/a.py'/>\n<browse url=\"https://example.com/docs\"/>\n<search>  e2b   docs </search>\n"
            '<preview port="3000"/>')
    narration, calls = protocol.parse(text)
    assert narration == "I'll create the file, then check it."
    assert [(c.tool, c.arg) for c in calls] == [
        ("run", "ls -la"), ("write", "src/a.py"), ("read", "src/a.py"), ("browse", "https://example.com/docs"),
        ("search", "e2b docs"), ("preview", "3000")]
    assert calls[1].body == "print(1)\n"  # the line break after the tag and the ``` fence are not part of the file


def test_a_final_answer_has_no_tools_and_steps_are_capped():
    assert protocol.parse("All done: the tests pass.") == ("All done: the tests pass.", [])
    _, calls = protocol.parse("<run>echo hi</run>" * 20)
    assert len(calls) == protocol.MAX_TOOLS_PER_STEP
    _, calls = protocol.parse('<preview port="99999"/><run>   </run>')
    assert calls == []  # an impossible port and an empty command are ignored


def test_live_text_hides_tags_even_half_written():
    assert protocol.strip_partial("Checking.\n<run>ls</run>\nNow <writ") == "Checking.\n\nNow <writ"
    assert protocol.strip_partial('Writing it.\n<write path="a.py">print(') == "Writing it."


# ------------------------------------------------------------------ sandbox rules
@pytest.mark.parametrize("command", [
    "./xmrig -o stratum+tcp://pool.example:3333", "nmap -sS 10.0.0.0/8", ":(){ :|:& };:", "hping3 --flood example.com",
])
def test_the_usage_policy_blocks_abuse(command):
    assert sb.policy_problem(command)


@pytest.mark.parametrize("command", ["npm install", "python -m pytest -q", "git status", "curl -s https://example.com"])
def test_normal_work_is_allowed(command):
    assert sb.policy_problem(command) is None


def test_file_paths_stay_in_the_project():
    assert sb.resolve("src/app.py") == f"{sb.HOME}/src/app.py"
    assert sb.resolve(f"{sb.HOME}/a.txt") == f"{sb.HOME}/a.txt"
    assert sb.resolve("/tmp/scratch.txt") == "/tmp/scratch.txt"
    for bad in ("../../etc/passwd", "/etc/passwd", ""):
        with pytest.raises(ValueError):
            sb.resolve(bad)


def test_long_output_keeps_its_start_and_end():
    text = "start\n" + "x" * 100_000 + "\nthe error is here"
    clipped = sb.clip(text, 1_000)
    assert clipped.startswith("start") and clipped.endswith("the error is here") and "characters cut" in clipped


def test_find_listing_is_parsed():
    listing = "d 4096 src\nf 18 src/app.py\n./node_modules\nf 120 package.json\n"
    entries = sb.parse_find(listing)
    assert [(e.path, e.is_dir) for e in entries] == [
        ("node_modules", True), ("package.json", False), ("src", True), ("src/app.py", False)]


async def test_demo_sandbox_keeps_files_but_runs_nothing():
    box = sb.DemoBox()
    out = await box.run("mkdir -p src && echo hello > src/a.txt && echo more >> src/a.txt && cat src/a.txt", timeout=5)
    assert out.ok and out.stdout == "hello\nmore\n"
    assert (await box.run("ls", timeout=5)).stdout == "src/\n"
    assert await box.write("src/b.py", "print(1)\n") == 9
    assert await box.read("src/b.py") == "print(1)\n"
    assert {e.path for e in await box.list()} == {"src", "src/a.txt", "src/b.py"}
    result = await box.run("python src/b.py", timeout=5)
    assert result.exit_code == 127 and "E2B_API_KEY" in result.stderr  # never executed
    await box.run("rm -rf src", timeout=5)
    assert await box.list() == []


async def test_e2b_results_and_failures_map_to_command_output():
    from e2b import CommandExitException, TimeoutException

    class Commands:
        def __init__(self, outcome):
            self.outcome = outcome

        async def run(self, cmd, cwd=None, timeout=None, on_stdout=None, on_stderr=None):
            if isinstance(self.outcome, Exception):
                if on_stdout:
                    on_stdout("partial\n")
                raise self.outcome
            on_stdout("ok\n")
            return type("R", (), {"stdout": "ok\n", "stderr": "", "exit_code": 0})()

    class Sbx:
        sandbox_id = "sbx123"

        def __init__(self, outcome):
            self.commands = Commands(outcome)

        def get_host(self, port):
            return f"{port}-sbx123.e2b.app"

    seen: list[tuple[str, str]] = []
    box = sb.E2BBox(Sbx(None))
    out = await box.run("echo ok", timeout=5, sink=lambda s, t: seen.append((s, t)))
    assert out.ok and out.stdout == "ok\n" and seen == [("stdout", "ok\n")]
    assert box.preview_url(3000) == "https://3000-sbx123.e2b.app"
    failed = await sb.E2BBox(Sbx(CommandExitException(stdout="", stderr="boom\n", exit_code=2, error=None))).run("x", timeout=5)
    assert failed.exit_code == 2 and failed.stderr == "boom\n" and not failed.ok
    slow = await sb.E2BBox(Sbx(TimeoutException("too slow"))).run("sleep 999", timeout=1)
    assert slow.timed_out and slow.exit_code == 124 and slow.stdout == "partial\n"


def test_sandbox_mode_follows_the_key_and_the_environment(monkeypatch, override):
    monkeypatch.setattr(sb, "e2b_key", lambda: "")
    override("sandbox_mode", "auto")
    override("app_env", "development")
    assert sb.sandboxes.mode() == ("demo", None)
    override("app_env", "production")
    kind, why = sb.sandboxes.mode()
    assert kind == "off" and "E2B_API_KEY" in why  # never a demo sandbox in production
    monkeypatch.setattr(sb, "e2b_key", lambda: "e2b_test_key_not_real")
    assert sb.sandboxes.mode() == ("e2b", None)
    override("sandbox_mode", "off")
    assert sb.sandboxes.mode()[0] == "off"


# ------------------------------------------------------------------ the loop, end to end
async def test_agent_mode_writes_runs_and_answers(client, demo_sandbox, monkeypatch):
    script = iter([
        "I'll create the file and check it.\n<write path=\"hello.py\">print('hi')</write>\n<run>cat hello.py && ls</run>",
        "Done: hello.py prints hi.",
    ])

    async def scripted(self, req, candidates, **kw):
        text = next(script)
        self.em.token(text, kw.get("lane", "main"))
        return ExecResult(text, candidates[0].model, "", "stop", 10, 20, 1, Usage(40, 20), 0.0)

    monkeypatch.setattr(Executor, "run", scripted)
    await signup(client, "agent@example.com")
    r = await client.post("/chat", json={"message": "make hello.py that prints hi", "mode": "agent"})
    assert r.status_code == 200, r.text
    events = parse_sse(r.text)
    names = [name for name, _ in events]
    assert ("sandbox", {"status": "ready", "kind": "demo"}) in events
    results = [data for name, data in events if name == "tool_result"]
    assert [(t["tool"], t["ok"]) for t in results] == [("write", True), ("run", True)]
    assert "print('hi')" in results[1]["output"] and "hello.py" in results[1]["output"]
    assert any(e["path"] == "hello.py" for e in next(d for n, d in events if n == "files")["entries"])
    assert names.count("agent_step") == 2
    done = next(data for name, data in events if name == "done")
    agent = done["meta"]["agent"]
    assert done["meta"]["strategy"] == "agent" and agent["sandbox"] == "demo"
    assert agent["steps"][-1]["text"] == "Done: hello.py prints hi." and agent["steps"][0]["tools"][1]["exit_code"] == 0

    # The Files panel reads the same sandbox, and only for the conversation's owner.
    cid = next(d for n, d in events if n == "meta")["conversation_id"]
    listing = (await client.get(f"/agent/{cid}/files")).json()
    assert listing["live"] and any(e["path"] == "hello.py" for e in listing["entries"])
    file = await client.get(f"/agent/{cid}/file", params={"path": "hello.py"})
    assert file.status_code == 200 and file.text == "print('hi')\n" and file.headers["content-type"].startswith("text/plain")
    await signup(client, "someone-else@example.com")
    assert (await client.get(f"/agent/{cid}/files")).status_code == 404
    assert (await client.get(f"/agent/{cid}/file", params={"path": "hello.py"})).status_code == 404


async def test_a_blocked_command_never_reaches_the_sandbox(client, demo_sandbox, monkeypatch):
    script = iter(["Mining now.\n<run>./xmrig -o stratum+tcp://pool:3333</run>", "I can't do that."])

    async def scripted(self, req, candidates, **kw):
        text = next(script)
        return ExecResult(text, candidates[0].model, "", "stop", 10, 20, 1, Usage(10, 10), 0.0)

    ran: list[str] = []
    original = sb.DemoBox.run

    async def spy(self, command, **kw):
        ran.append(command)
        return await original(self, command, **kw)

    monkeypatch.setattr(Executor, "run", scripted)
    monkeypatch.setattr(sb.DemoBox, "run", spy)
    await signup(client, "agent-policy@example.com")
    events = parse_sse((await client.post("/chat", json={"message": "mine some coins", "mode": "agent"})).text)
    result = next(data for name, data in events if name == "tool_result")
    assert result["ok"] is False and "usage policy" in result["output"] and ran == []


async def test_guests_are_asked_to_sign_up_for_agent_mode(client, demo_sandbox):
    client.cookies.clear()
    assert (await client.post("/auth/guest")).status_code == 200
    r = await client.post("/chat", json={"message": "/terminal ls", "mode": "auto"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "signup_required"


async def test_agent_mode_says_so_when_no_sandbox_is_available(client, monkeypatch):
    monkeypatch.setattr(sb.sandboxes, "mode", lambda: ("off", "Agent mode needs a sandbox provider. Add E2B_API_KEY to .env."))
    await signup(client, "agent-off@example.com")
    r = await client.post("/chat", json={"message": "run my tests", "mode": "agent"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "agent_off"
    status = (await client.get("/agent/status")).json()
    assert status["available"] is False and "E2B_API_KEY" in status["hint"]
