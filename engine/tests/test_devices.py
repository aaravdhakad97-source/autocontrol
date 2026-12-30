"""Lumisk Link: pairing a computer, its job queue, and the owner's Allow / Deny before risky actions."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from test_custom_providers import signup as signup_as
from test_projects_signin import signup

from app.agent import protocol
from app.agent.pc import describe, needs_ok, run_pc
from app.devices_hub import Hub, hub
from app.engine.classifier import wants_3d, wants_computer
from app.engine.site import static_review, undefined_objects


def test_pc_tags_are_parsed_and_shown_without_file_contents():
    text = ('Opening it.\n<pc do="open" target="https://www.youtube.com"/>\n<pc do="run" cwd="C:\\code">npm test</pc>\n'
            '<pc do="write" path="C:\\code\\a.txt">\nhello\n</pc>')
    narration, calls = protocol.parse(text)
    assert narration == "Opening it."
    assert [(c.tool, c.arg) for c in calls] == [("pc", "open"), ("pc", "run"), ("pc", "write")]
    assert calls[0].public() == {"action": "open", "target": "https://www.youtube.com"}
    assert calls[1].public()["command"] == "npm test" and calls[1].attrs["cwd"] == "C:\\code"
    assert calls[2].public() == {"action": "write", "path": "C:\\code\\a.txt", "bytes": 6}
    assert protocol.strip_partial('Sure <pc do="run">dir') == "Sure"


def test_computer_requests_are_recognised():
    for text in ("open youtube", "open youtube and play lofi music", "make a folder called Projects in my Documents",
                 "take a screenshot", "rename all files in my downloads folder by date", "launch spotify",
                 "open microsoft edge", "open microsoft edge in my pc", "open google chrome", "launch ms word"):
        assert wants_computer(text), text
    for text in ("what is youtube", "how do I open task manager", "write a python script that renames files",
                 "explain how folders work", "hi", "build me a website for my bakery"):
        assert not wants_computer(text), text


def test_websites_open_without_asking_but_everything_risky_asks():
    assert not needs_ok("open", {"target": "https://www.youtube.com"})
    assert not needs_ok("list", {"path": "C:\\x"})
    for action, args in [("open", {"target": "notepad"}), ("open", {"target": "javascript:alert(1)"}),
                         ("run", {"text": "dir"}), ("delete", {"path": "C:\\x"}), ("read", {"path": "C:\\x\\.env"}),
                         ("type", {"text": "hi"}), ("screen", {}), ("click", {"x": 1, "y": 2})]:
        assert needs_ok(action, args), action
    assert "passwords or keys" in describe("read", {"path": "C:\\proj\\.env"}, "Laptop")
    assert describe("delete", {"path": "C:\\a"}, "Laptop") == "Move C:\\a to the Recycle Bin on Laptop"


async def test_pairing_codes_work_once_and_answers_need_the_owner():
    h = Hub()
    code = h.new_code("u1")
    assert len(code) == 8
    assert h.use_code(code[:4] + "-" + code[4:].lower()) == ("u1", False)
    assert h.use_code(code) is None  # once only

    approval = h.open_approval("u1", "chat1", "dev1", "run")
    assert not h.answer("someone-else", approval, True)
    waiter = asyncio.create_task(h.wait_approval(approval, timeout=5))
    await asyncio.sleep(0)
    assert h.answer("u1", approval, True, for_chat=True)
    assert await waiter == "allow"
    assert h.pre_approved("chat1", "dev1", "run") and not h.pre_approved("chat1", "dev1", "delete")


async def test_a_computer_pairs_polls_and_returns_results(client):
    await signup(client, "link@example.com")
    code = (await client.post("/devices/pair-code")).json()["code"]
    paired = await client.post("/devices/pair", json={"code": code, "name": "Test laptop", "platform": "windows",
                                                      "report": {"folders": ["C:\\Users\\t\\Documents"],
                                                                 "abilities": {"files": True, "terminal": False}}})
    assert paired.status_code == 200, paired.text
    token, device_id = paired.json()["token"], paired.json()["device_id"]
    assert (await client.post("/devices/pair", json={"code": code, "name": "Again"})).status_code == 400

    device_headers = {"x-device-token": token}
    assert (await client.get("/devices/link/poll?wait=0", headers={"x-device-token": "x" * 40})).status_code == 401
    assert (await client.get("/devices/link/poll?wait=0", headers=device_headers)).json() == {"job": None}

    listed = (await client.get("/devices")).json()["devices"]
    assert listed[0]["name"] == "Test laptop" and listed[0]["online"] is True
    assert listed[0]["abilities"] == {"files": True, "terminal": False, "control": False}
    assert "token" not in str(listed)

    async def computer():
        job = (await client.get("/devices/link/poll?wait=5", headers=device_headers)).json()["job"]
        assert job["action"] == "list"
        await client.post("/devices/link/result", headers=device_headers,
                          json={"job_id": job["id"], "ok": True, "output": "a.txt\nb.txt"})

    worker = asyncio.create_task(computer())
    result = await hub.run(device_id, "list", {"path": "C:\\Users\\t\\Documents"}, timeout=10)
    await worker
    assert result["ok"] and result["output"] == "a.txt\nb.txt"

    # A poll that was open while the computer was removed doesn't bring it back as "online".
    open_poll = asyncio.create_task(client.get("/devices/link/poll?wait=1", headers=device_headers))
    await asyncio.sleep(0.2)
    hub.forget(device_id)
    await open_poll
    assert not hub.is_online(device_id)
    await client.get("/devices/link/poll?wait=0", headers=device_headers)  # its next poll is welcome again
    assert hub.is_online(device_id)

    # Pausing cuts it off; removing it makes the token useless.
    await client.patch(f"/devices/{device_id}", json={"enabled": False})
    assert (await client.get("/devices/link/poll?wait=0", headers=device_headers)).status_code == 403
    assert (await client.delete(f"/devices/{device_id}")).json() == {"ok": True}
    assert (await client.get("/devices/link/poll?wait=0", headers=device_headers)).status_code == 401


class _Events:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def emit(self, name, **data):
        self.events.append((name, data))

    def step(self, *args, **kwargs):
        pass


async def test_risky_actions_wait_for_allow_and_a_no_is_respected():
    live = hub.seen("dev-test", "owner", "Laptop", "windows",
                    {"folders": ["C:\\work"], "abilities": {"files": True, "terminal": True, "control": False}})
    ctx = SimpleNamespace(devices=[live], conversation_id="c1", user_id="owner", remaining=lambda: 200.0, tools_used=[])
    run_call = protocol.ToolCall("pc", "run", "Get-ChildItem", {"cwd": "C:\\work"})

    # Declined: nothing is sent to the computer.
    em = _Events()
    task = asyncio.create_task(run_pc(run_call, ctx, em, "s1t0"))
    while not any(e[0] == "approval" for e in em.events):
        await asyncio.sleep(0.01)
    approval = next(d for n, d in em.events if n == "approval")
    assert "Get-ChildItem" in approval["text"] and "Laptop" in approval["text"]
    hub.answer("owner", approval["approval_id"], False)
    extra, text, image = await task
    assert extra["approval"]["state"] == "deny" and "NOT done" in text
    assert live.queue.empty()

    # Allowed: the job goes to the computer and its output comes back.
    em = _Events()
    task = asyncio.create_task(run_pc(run_call, ctx, em, "s1t1"))
    while not any(e[0] == "approval" for e in em.events):
        await asyncio.sleep(0.01)
    hub.answer("owner", next(d for n, d in em.events if n == "approval")["approval_id"], True)
    job = await hub.next_job("dev-test", 5)
    assert job["action"] == "run" and job["args"] == {"cwd": "C:\\work", "text": "Get-ChildItem"}
    hub.finish("dev-test", job["id"], {"ok": True, "output": "exit code 0\nfile.txt"})
    extra, text, image = await task
    assert extra["ok"] and "file.txt" in text and ("approval_result", {"id": "s1t1", "decision": "allow"}) in em.events

    # Abilities the computer didn't allow are refused before anyone is asked.
    em = _Events()
    try:
        await run_pc(protocol.ToolCall("pc", "screen", "", {}), ctx, em, "s1t2")
        raise AssertionError("expected a refusal")
    except ValueError as err:
        assert "doesn't allow screen and app control" in str(err)
    assert not em.events
    hub.forget("dev-test")


def test_3d_builds_may_load_pinned_three_js_only():
    assert wants_3d("add 3d animations to my portfolio") and wants_3d("a three.js hero") and not wants_3d("a bakery site")
    page = ('<html><head><title>x</title><script type="importmap">{"imports":{"three":'
            '"https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js"}}</script></head><body>'
            + "<p>hello</p>" * 100 + '<script type="module">\nimport * as THREE from "three";\n'
            "THREE.ColorManagement.enabled = true;\nconst scene = new THREE.Scene();\n</script></body></html>")
    assert not any("external" in issue for issue in static_review(page))
    assert undefined_objects(page) == []
    other = page.replace("</head>", '<script src="https://evil.example/x.js"></script></head>')
    assert any("external scripts" in issue for issue in static_review(other))


async def test_a_computer_request_without_a_computer_says_how_to_connect(client, monkeypatch, fresh_health):
    from test_projects_signin import parse_sse, spy_on_models
    from app import local_link

    monkeypatch.setattr(local_link, "node_path", lambda: None)  # this computer can't be connected from here
    await signup(client, "nolink@example.com")
    seen = spy_on_models(monkeypatch)
    res = await client.post("/chat", json={"message": "open microsoft edge"})
    events = parse_sse(res.text)
    done = next(d for n, d in events if n == "done")
    assert done["meta"]["strategy"] != "agent"  # nothing to act on yet
    assert any("Your computers" in note for note in done["meta"].get("notes", []))
    assert any("no computer of theirs is connected" in user_turn for _, user_turn in seen)


async def test_the_setup_file_can_fetch_lumisk_link(client):
    res = await client.get("/devices/link/script")
    assert res.status_code == 200 and "javascript" in res.headers["content-type"]
    assert 'case "setup"' in res.text and "Lumisk Link" in res.text


async def test_one_allow_on_the_screen_connects_this_computer(client, monkeypatch, override, no_real_link):
    from app import connect_here
    from app.routes import devices as routes

    override("app_env", "development")
    monkeypatch.setattr(routes.connect_here.local_link, "node_path", lambda: "node")
    body = {"server": "http://localhost:3000"}

    # Any signed-in account may ask; the window on the computer's own screen names it, and only someone there answers.
    user = await signup_as(client, "member-pc@example.com", admin=False)
    assert (await client.get("/devices")).json()["can_connect_here"] is True
    first = await client.post("/devices/connect-here", json=body)
    assert first.json()["status"] == "asking"
    code, server, name, asked_by = no_real_link[-1]
    assert server == "http://localhost:3000" and asked_by == "member-pc@example.com"
    # Asking again while the window is open doesn't open a second one.
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "asking"
    assert len(no_real_link) == 1
    assert (await client.get("/devices")).json()["asking"] is True

    # Deny: Link reports it, and opening Lumisk again doesn't ask again for a while (a button press still does).
    assert (await client.post("/devices/link/declined", json={"code": code})).json() == {"ok": True}
    assert (await client.post("/devices/pair", json={"code": code, "name": name})).status_code == 400
    assert (await client.post("/devices/connect-here", json={**body, "auto": True})).json()["status"] == "quiet"
    assert await connect_here.wait(user["id"], timeout=1) == "declined"

    # Allow: Link pairs with full access, replacing this computer's old entry.
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "asking"
    report = {"folders": ["C:\\Users\\me"], "abilities": {"files": True, "terminal": True, "control": True}, "full_access": True}

    async def allow_on_screen() -> str:
        paired = await client.post("/devices/pair", json={"code": no_real_link[-1][0], "name": name, "platform": "windows",
                                                          "report": report})
        assert paired.status_code == 200, paired.text
        token = paired.json()["token"]
        await client.get("/devices/link/poll?wait=0", headers={"x-device-token": token})  # Link comes online
        return paired.json()["device_id"]

    first_id = await allow_on_screen()
    assert not connect_here.asking(user["id"])
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "connected"
    # Connecting again later (say Link was uninstalled) replaces this computer's old entry instead of adding one.
    hub.forget(first_id)
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "asking"
    await allow_on_screen()
    devices = (await client.get("/devices")).json()["devices"]
    assert len(devices) == 1 and devices[0]["full_access"] is True and devices[0]["online"] is True

    # "Ask first" turns the per-action Allow / Deny back on.
    changed = await client.patch(f"/devices/{devices[0]['id']}", json={"full_access": False})
    assert changed.json()["device"]["full_access"] is False
    await client.delete(f"/devices/{devices[0]['id']}")

    # Guests never get it.
    client.cookies.clear()
    await client.post("/auth/guest")
    assert (await client.post("/devices/connect-here", json=body)).status_code in (401, 403)

async def test_full_access_runs_without_asking():
    live = hub.seen("dev-full", "owner-full", "Laptop", "windows",
                    {"folders": ["C:\\Users\\me"], "abilities": {"files": True, "terminal": True, "control": True},
                     "full_access": True}, full_access=True)
    ctx = SimpleNamespace(devices=[live], conversation_id="c2", user_id="owner-full", remaining=lambda: 200.0, tools_used=[],
                          hands_free=False)
    em = _Events()
    task = asyncio.create_task(run_pc(protocol.ToolCall("pc", "run", "Get-ChildItem", {"cwd": "C:\\Users\\me"}), ctx, em, "s1t0"))
    job = await hub.next_job("dev-full", 5)
    hub.finish("dev-full", job["id"], {"ok": True, "output": "exit code 0\nnotes.txt"})
    extra, text, image = await task
    assert extra["ok"] and "notes.txt" in text
    assert not any(name == "approval" for name, _ in em.events)
    hub.forget("dev-full")

async def test_asking_for_an_app_opens_the_allow_window_and_respects_deny(client, monkeypatch, override, fresh_health,
                                                                          no_real_link):
    from test_projects_signin import parse_sse
    from app import connect_here, local_link

    override("app_env", "development")
    monkeypatch.setattr(local_link, "node_path", lambda: "node")
    await signup(client, "askwindow@example.com")

    async def press_deny():
        while not no_real_link:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        connect_here.decline(no_real_link[-1][0])

    deny = asyncio.create_task(press_deny())
    res = await client.post("/chat", json={"message": "open microsoft edge"})
    await deny
    events = parse_sse(res.text)
    assert no_real_link and no_real_link[-1][3] == "askwindow@example.com"
    steps = " ".join(str(d.get("text")) for n, d in events if n == "thinking")
    assert "press Allow" in steps
    assert ("computer_ask", {"status": "declined"}) in events
    done = next(d for n, d in events if n == "done")
    assert done["meta"]["strategy"] == "agent"
    assert any("didn't get permission" in note for note in done["meta"].get("notes", []))

async def test_an_allowed_computer_reconnects_without_asking_again(client, monkeypatch, override, no_real_link, tmp_path):
    import time

    from app import connect_here, local_link

    override("app_env", "development")
    monkeypatch.setattr(local_link, "node_path", lambda: "node")
    user = await signup_as(client, "resume-pc@example.com", admin=False)
    body = {"server": "http://localhost:3000"}
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "asking"
    code, _, name, _ = no_real_link[-1]
    paired = await client.post("/devices/pair", json={"code": code, "name": name, "report": {"full_access": True}})
    assert paired.status_code == 200
    connect_here._finishing.pop(user["id"])  # that was long ago, not a moment after pressing Allow
    # Link isn't running (say the terminal that started Lumisk was closed), but its saved key is here.
    (tmp_path / "lumisk-link").mkdir()
    (tmp_path / "lumisk-link" / "config.json").write_text('{"token": "protected"}', encoding="utf-8")
    assert (await client.post("/devices/connect-here", json={**body, "auto": True})).json()["status"] == "starting"
    assert no_real_link[-1] == ("start",)
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "starting"  # not twice
    assert no_real_link.count(("start",)) == 1
    # It didn't come online (its key was removed, say): Lumisk asks on the screen again.
    connect_here._resumed[user["id"]] -= connect_here.RESUME_WAIT_S + 1
    assert (await client.post("/devices/connect-here", json=body)).json()["status"] == "asking"
    assert len(no_real_link[-1]) == 4
    await client.delete(f"/devices/{paired.json()['device_id']}")
    connect_here._pending.pop(user["id"], None)
    del time