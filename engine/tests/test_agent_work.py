"""How the agent works: reading what models really write, its plan, checking files before "done", apps that ask first,
signing in to apps (against a pretend service) and scheduled tasks."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app import apps as app_lib
from app import mcp, mcp_oauth, routines
from app.agent import check, jscan, protocol
from app.engine import classifier, prompts
from app.agent import sandbox as sb
from app.db import SessionLocal
from app.devices_hub import hub
from app.engine.executor import ExecResult, Executor
from app.models import AppConnection, Routine, utcnow
from app.providers.base import Usage
from app.security import decrypt_secret, encrypt_secret

from test_projects_signin import parse_sse, signup


def play(monkeypatch, *replies: str) -> list[list[dict]]:
    """The model answers with these, in order. Returns the messages it was given each time."""
    script, seen = iter(replies), []

    async def scripted(self, req, candidates, **kw):
        seen.append(req.messages)
        return ExecResult(next(script), candidates[0].model, "", "stop", 10, 20, 1, Usage(10, 10), 0.0)

    monkeypatch.setattr(Executor, "run", scripted)
    monkeypatch.setattr(sb.sandboxes, "mode", lambda: ("demo", None))
    return seen


# ------------------------------------------------------------------ what models write
def test_a_models_own_call_format_is_understood():
    raw = '<|start|>assistant<|channel|>commentary to=pc do="list" path="C:\\Users\\me\\code"/><|call|>'
    said, calls = protocol.parse(raw)
    assert said == "" and calls[0].tool == "pc" and calls[0].arg == "list" and calls[0].attrs["path"] == "C:\\Users\\me\\code"

    raw = ('<|channel|>analysis<|message|>secret thoughts<|end|><|start|>assistant<|channel|>commentary to=functions.write '
           '<|constrain|>json<|message|>{"path": "a.py", "content": "print(1)"}<|call|>')
    said, calls = protocol.parse(raw)
    assert said == "" and calls[0].tool == "write" and calls[0].arg == "a.py" and calls[0].body.strip() == "print(1)"

    _, calls = protocol.parse('<|channel|>commentary to=app<|message|>{"tool": "mail.send", "arguments": {"to": "a"}}<|call|>')
    assert calls[0].arg == "mail.send" and json.loads(calls[0].body) == {"to": "a"}
    assert protocol.parse("<|channel|>final<|message|>All done.<|end|>")[0] == "All done."


def test_ordinary_text_is_left_alone():
    for text in ("Write to=pc in the config, then a < b and <b>bold</b>.", "Use `<|` to pipe.", "Send it to = run"):
        assert protocol.tidy(text) == text and protocol.parse(text)[1] == []


def test_plans_and_finished_steps_are_read_and_hidden():
    text = "Here goes.\n<plan>\n1. Make the page\n- [ ] Add **styles**\n</plan>\n<run>ls</run>\n<done step=\"1\"/>"
    assert protocol.plan_of(text) == (["Make the page", "Add styles"], [1])
    said, calls = protocol.parse(text)
    assert said == "Here goes." and len(calls) == 1
    assert "plan" not in protocol.strip_partial("Here goes.\n<plan>\n1. Make")
    assert len(protocol.plan_of("<plan>" + "\n".join(f"{i}. step" for i in range(30)) + "</plan>")[0]) == 10


def test_a_file_that_was_cut_off_is_noticed():
    assert protocol.cut_off('Now.\n<write path="a.html"><html><body>') == '<write path="a.html">'
    assert protocol.parse('Now.\n<write path="a.html"><html><body>') == ("Now.", [])
    assert protocol.cut_off('<write path="a.txt">x</write> <read path="b"/>') is None


# ------------------------------------------------------------------ checking before "done"
async def test_missing_and_broken_files_are_found():
    page = '<!doctype html><html><link href="style.css"><script src="app.js"></script><button id="go"></button></html>'
    good = {"C:\\x\\index.html": page, "C:\\x\\style.css": "a{b:c}", "C:\\x\\app.js": "document.getElementById('go').onclick = () => 1;"}
    ask = "Build a to-do app with index.html, style.css and app.js. Use Node.js."
    assert await check.problems(good, ask) == []
    missing = {k: v for k, v in good.items() if "index" not in k}
    assert any("index.html" in p for p in await check.problems(missing, ask))
    assert await check.problems(missing, ask, seen="f 200 index.html") == []  # it was there already
    assert any("app.js" in p and "haven't written" in p for p in await check.problems({"index.html": page, "style.css": ""}, "x"))
    bad = await check.problems({**good, "C:\\x\\app.js": "document.getElementById('start').onclick = () => 1;"}, ask)
    assert any("#start" in p for p in bad)


@pytest.mark.parametrize("name,body,word", [
    ("a.py", "def f(:\n  pass", "parse"), ("a.json", "{'a': 1}", "JSON"), ("a.js", "function (", "parse"), ("a.css", "a{b:c", "missing"),
    ("a.html", "<html><body>hi", "stops before"), ("a.py", "x = 1\n# rest of the code here\n", "placeholder")])
async def test_each_kind_of_file_is_checked(name, body, word):
    assert word in " ".join(await check.problems({name: body}, "x"))


async def test_modern_files_are_not_called_broken():
    files = {"m.js": "import {a} from './a.js';\nexport const b = await a();", "a.js": "export const a = async () => 1;",
             "App.jsx": "export default () => <p>hi</p>;", "t.ts": "let a: number = 1;", "c.js": "const x = {a: 1, ...{}}; x?.a ?? 2;"}
    assert await check.problems(files, "x") == []


@pytest.mark.parametrize("code", [
    "const a = b / c / d; const r = /[/'\"]+\\//g.test(x);", "`a ${b ? `c ${d({e: 1})}` : '}'} f`", "if (x) /'/.test(y); // it's fine",
    "/* ( */ f(')', \"(\");", "x = y++ / 2; z = (a) / 2 / 'b'.length;", "#!/usr/bin/env node\nlet s = 'a\\\nb';"])
def test_whole_javascript_is_left_alone(code):
    assert jscan.problem(code) is None


@pytest.mark.parametrize("code,word", [
    ("f(1;\n}", "closed with"), ("a = [1, 2", "[ from line 1"), ("let s = 'it", "quotes"), ("`a ${b", "never closed"), ("x() }", "too many"),
    ("/* a", "comment"), ("function a() {\n  if (b) {\n  }\n", "line 1")])
def test_broken_javascript_is_noticed(code, word):
    assert word in (jscan.problem(code) or "")


PLAIN = {"index.html": "<!DOCTYPE html><html><body><ul id='l'></ul><script src='app.js'></script></body></html>",
         "styles.css": "body{color:#333}", "app.js": "const li = document.createElement('li'); b.textContent = '✕'; const t = prompt('Edit');"}


def test_a_bare_page_gets_one_round_of_design():
    found = " ".join(check.polish(PLAIN))
    for word in ("pop-ups", "bare", ":root", "keyboard focus", "transitions", "small screens", "empty state", "aria-label"):
        assert word in found
    assert check.polish({"tool.py": "print(1)"}) == []
    good = (":root{--a:#111;--b:#222;--c:4px;--d:8px} a{color:var(--a);background:var(--b);padding:var(--c);margin:var(--d);transition:all .2s}"
            "a:focus-visible{outline:2px solid} @media (max-width:600px){a{padding:2px}}" + "".join(f".c{i}{{margin:{i}px;padding:{i}px}}" for i in range(120)))
    assert check.polish({**PLAIN, "styles.css": good, "app.js": "const empty = 'No tasks yet'; li.map(x => x)"}) == []


@pytest.mark.parametrize("text,yes", [
    ("Build a to-do app with index.html", True), ("create a landing page for my cafe", True), ("write a python script that sorts files", False),
    ("what is an app?", False)])
def test_design_only_counts_for_pages(text, yes):
    assert check.builds_page(text) is yes


@pytest.mark.parametrize("text,yes", [
    ("Send Riya a WhatsApp message saying I'm late", True), ("message mum on whatsapp", True), ("how do I send a whatsapp message?", False),
    ("build a whatsapp clone", False), ("what is whatsapp", False)])
def test_whatsapp_goes_to_the_connected_computer(text, yes):
    assert classifier.wants_chat_app(text) is yes


async def test_the_agent_is_sent_back_until_its_files_are_there(client, monkeypatch):
    page = '<!doctype html><html><head><link rel="stylesheet" href="style.css"></head><body>Hi</body></html>'
    seen = play(monkeypatch,
                '<plan>\n1. Styles\n2. Page\n</plan>',
                '<write path="style.css">body{color:red}</write>',
                'Finished! <done step="1"/>',
                f'<write path="index.html">{page}</write>',
                "The page is there.",
                '<write path="style.css">body{color:blue}</write>',
                "Open index.html to see it.")
    await signup(client, "sent-back@example.com")
    events = parse_sse((await client.post("/chat", json={"message": "Make a page with index.html and style.css", "mode": "agent"})).text)
    assert "Now do step 1" in seen[1][-1]["content"]
    assert "index.html" in seen[3][-1]["content"] and "Not finished yet" in seen[3][-1]["content"]
    assert "first draft" in seen[5][-1]["content"] and len(seen) == 7  # the design is improved once, not again and again
    done = next(d for n, d in events if n == "done")
    assert done["content"] == "Open index.html to see it." and not any("Not everything" in n for n in done["meta"]["notes"])
    todos = [d["items"] for n, d in events if n == "todo"]
    assert [t["status"] for t in todos[0]] == ["doing", "open"] and [t["status"] for t in todos[-1]] == ["done", "done"]
    assert done["meta"]["agent"]["todo"][1]["text"] == "Page"


async def test_it_says_so_when_something_is_still_wrong(client, monkeypatch):
    play(monkeypatch, '<write path="a.py">def f(:</write>', "Done.", "Done.", "Done.", "Done.")
    await signup(client, "still-wrong@example.com")
    events = parse_sse((await client.post("/chat", json={"message": "Write a.py", "mode": "agent"})).text)
    assert any("a.py doesn't parse" in n for n in next(d for n, d in events if n == "done")["meta"]["notes"])


# ------------------------------------------------------------------ apps
MAIL = [{"name": "search_messages", "description": "Search mail", "schema": {"properties": {"q": {"type": "string"}}, "required": ["q"]}},
        {"name": "send_message", "description": "Send mail",
         "schema": {"properties": {"to": {"type": "array"}, "text": {"type": "string"}}, "required": ["to"]}},
        {"name": "delete_message", "description": "Delete mail", "schema": {}}]


def test_reading_is_free_and_everything_else_asks():
    def tool(name, read_only=None):
        return {"name": name, "read_only": read_only}
    for name in ("search_messages", "getThread", "list-files", "ask_question"):
        assert app_lib.reads_only(tool(name)), name
    for name in ("send_message", "createEvent", "upload_video", "delete_file", "run_action", "youtube_upload_video", "get_and_send"):
        assert not app_lib.reads_only(tool(name)), name
    assert not app_lib.reads_only(tool("delete_all", True))  # what a server says about itself doesn't open a dangerous one
    assert not app_lib.reads_only(tool("mystery"))
    auto = {"name": "Mail", "auto": True}
    assert not app_lib.must_ask(auto, tool("send_message"), {})
    assert app_lib.must_ask(auto, tool("delete_message"), {}) and app_lib.must_ask(auto, tool("run_action"), {"action": "gmail_delete_email"})
    assert app_lib.must_ask({"name": "Mail"}, tool("send_message"), {})


def test_requests_find_the_connected_app():
    mail = {"slug": "gmail", "name": "Gmail", "tools": MAIL}
    video = {"slug": "heygen", "name": "HeyGen", "tools": [{"name": "create_video"}]}
    def names(text):
        return [a["name"] for a in app_lib.about(text, [mail, video])]
    assert names("Check my email and tell me what matters") == ["Gmail"]
    assert names("make a 30 second video about coffee") == ["HeyGen"]
    assert names("what is the capital of France") == [] and names("write a poem about rain") == []
    assert "Gmail" in app_lib.missing_for("read my unread emails") and app_lib.missing_for("how do I send an email in Python") == ""


def test_arguments_are_tidied():
    schema = {"properties": {"maxResults": {"type": "integer"}, "to": {"type": "array"}}, "required": ["to"], "additionalProperties": False}
    assert app_lib.tidy({"max_results": "5", "to": "a@example.com"}, schema) == ({"maxResults": 5, "to": ["a@example.com"]}, "")
    assert "missing: to" in app_lib.tidy({}, schema)[1]


async def connect_mail(user_id: str, **more) -> str:
    async with SessionLocal() as session:
        app = AppConnection(user_id=user_id, name="Gmail", slug="gmail", url="https://mail.example.com/mcp", tools=MAIL, status="Connected",
                            enabled=True, token_enc=encrypt_secret("tok"), **more)
        session.add(app)
        await session.commit()
        return app.id


async def user_id_of(client) -> str:
    from sqlalchemy import select

    from app.models import User
    email = (await client.get("/auth/me")).json()["user"]["email"]
    async with SessionLocal() as session:
        return (await session.execute(select(User.id).where(User.email == email))).scalar_one()


@pytest.mark.parametrize("answer", [True, False])
async def test_sending_waits_for_the_users_ok(client, monkeypatch, answer):
    sent, asked = [], []

    async def fake_call(url, token, name, arguments):
        sent.append((name, arguments))
        return True, "ok"

    async def fake_wait(approval_id, timeout=0):
        entry = hub.approvals.pop(approval_id)
        asked.append((entry.device_id, entry.action))
        return "allow" if answer else "deny"

    monkeypatch.setattr(mcp, "call_tool", fake_call)
    monkeypatch.setattr(hub, "wait_approval", fake_wait)
    seen = play(monkeypatch, '<app tool="gmail.search_messages">{"q": "Riya"}</app>',
                '<app tool="gmail.send_message">{"to": "riya@example.com", "text": "On my way"}</app>', "That's it.")
    await signup(client, f"mail-{answer}@example.com".lower())
    await connect_mail(await user_id_of(client))
    # No Agent mode chosen: the connected app is enough to get it done.
    events = parse_sse((await client.post("/chat", json={"message": "Send an email to Riya that I'm on my way"})).text)
    assert asked == [("app:gmail", "send_message")]  # looking things up didn't ask
    assert [name for name, _ in sent] == (["search_messages", "send_message"] if answer else ["search_messages"])
    card = next(d for n, d in events if n == "approval")
    assert "riya@example.com" in card["text"] and "On my way" in card["text"] and card["action"] == "confirm"
    if answer:
        assert sent[1][1]["to"] == ["riya@example.com"]
    else:
        assert "declined" in seen[-1][-1]["content"]


# ------------------------------------------------------------------ signing in to an app
class Service:
    """An app and its sign-in service, both pretend."""

    def __init__(self, register: bool = True, s256: bool = True, expires: int = 3600):
        self.register, self.s256, self.expires = register, s256, expires
        self.tokens: list[dict] = []
        self.valid = {"access-1"}
        self.challenge = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path, request.content.decode()
        if path == "/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(200, json={"resource": "https://app.example.com/mcp", "authorization_servers": ["https://login.example.com"],
                                             "scopes_supported": ["mail.read", "mail.send"]})
        if path == "/.well-known/oauth-authorization-server" and request.url.host == "login.example.com":
            return httpx.Response(200, json={
                "issuer": "https://login.example.com", "authorization_endpoint": "https://login.example.com/authorize",
                "token_endpoint": "https://login.example.com/token", "token_endpoint_auth_methods_supported": ["none"],
                "code_challenge_methods_supported": ["S256"] if self.s256 else ["plain"],
                **({"registration_endpoint": "https://login.example.com/register"} if self.register else {})})
        if path == "/register":
            assert json.loads(body)["redirect_uris"] == [mcp_oauth.redirect_uri()]
            return httpx.Response(201, json={"client_id": "client-9"})
        if path == "/token":
            form = {k: v[0] for k, v in parse_qs(body).items()}
            self.tokens.append(form)
            if form["grant_type"] == "authorization_code":
                digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
                if form["code"] != "good-code" or digest != self.challenge:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": self.expires})
            if form["refresh_token"] != "refresh-1":
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.valid = {"access-2"}
            return httpx.Response(200, json={"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600})
        if path == "/mcp":
            if request.headers.get("authorization", "").removeprefix("Bearer ") not in self.valid:
                return httpx.Response(401, headers={"WWW-Authenticate": 'Bearer scope="mail.read"'})
            msg = json.loads(body)
            result = {"initialize": {"protocolVersion": mcp.PROTOCOL}, "tools/list": {"tools": [
                {"name": "search_messages", "annotations": {"readOnlyHint": True}, "inputSchema": {}}]},
                "tools/call": {"content": [{"type": "text", "text": "2 messages"}]}}.get(msg["method"], {})
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": msg.get("id"), "result": result})
        return httpx.Response(404)


@pytest.fixture
def service(monkeypatch):
    def use(**options) -> Service:
        made = Service(**options)

        async def target(url):
            assert url.startswith("https://")
            return url, {}, {}
        monkeypatch.setattr(mcp, "_target", target)
        monkeypatch.setattr(mcp, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(made)))
        return made
    return use


async def begin(client, made: Service) -> dict[str, str]:
    r = await client.post("/apps/signin", json={"name": "Mailbox", "url": "https://app.example.com/mcp"})
    assert r.status_code == 200, r.text
    page = urlsplit(r.json()["url"])
    asked = {k: v[0] for k, v in parse_qs(page.query).items()}
    assert page.netloc == "login.example.com" and asked["code_challenge_method"] == "S256"
    assert asked["resource"] == "https://app.example.com/mcp" and asked["scope"] == "mail.read" and asked["client_id"] == "client-9"
    made.challenge = asked["code_challenge"]
    return asked


async def test_signing_in_to_an_app(client, service):
    made = service()
    await signup(client, "signin-app@example.com")
    asked = await begin(client, made)
    r = await client.get("/apps/signin/callback", params={"code": "good-code", "state": asked["state"], "iss": "https://login.example.com"})
    assert r.status_code == 302 and r.headers["location"] == "/plugins?connected=Mailbox#apps"
    listing = (await client.get("/apps")).text
    app = json.loads(listing)["apps"][0]
    assert app["signed_in"] and not app["auto"] and app["tools"][0]["asks"] is False
    assert "access-1" not in listing and "refresh-1" not in listing
    async with SessionLocal() as session:
        row = await session.get(AppConnection, app["id"])
        assert "refresh-1" not in row.oauth_enc and "refresh-1" in decrypt_secret(row.oauth_enc) and "access-1" not in row.token_enc
    again = await client.get("/apps/signin/callback", params={"code": "good-code", "state": asked["state"]})
    assert "app_error=expired" in again.headers["location"]  # a state works once


async def test_a_sign_in_belongs_to_the_account_that_started_it(client, service):
    made = service()
    await signup(client, "starts-it@example.com")
    asked = await begin(client, made)
    await signup(client, "somebody-else@example.com")
    r = await client.get("/apps/signin/callback", params={"code": "good-code", "state": asked["state"]})
    assert "app_error=expired" in r.headers["location"] and made.tokens == []
    assert (await client.get("/apps")).json()["apps"] == []


async def test_an_answer_from_another_service_is_refused(client, service):
    made = service()
    await signup(client, "mixup@example.com")
    asked = await begin(client, made)
    r = await client.get("/apps/signin/callback", params={"code": "good-code", "state": asked["state"], "iss": "https://evil.example.com"})
    assert "app_error=refused" in r.headers["location"] and made.tokens == []


async def test_services_that_need_a_registered_app_say_so(client, service):
    service(register=False)
    await signup(client, "needs-client@example.com")
    body = {"name": "Mailbox", "url": "https://app.example.com/mcp"}
    assert (await client.post("/apps/signin", json=body)).json()["error"]["code"] == "needs_client"
    r = await client.post("/apps/signin", json={**body, "client_id": "mine"})
    assert "client_id=mine" in r.json()["url"]
    assert (await client.post("/apps", json=body)).json()["error"]["code"] == "needs_sign_in"
    service(s256=False)
    assert (await client.post("/apps/signin", json=body)).status_code == 400


async def test_an_expired_sign_in_is_renewed_once(client, service):
    made = service(expires=30)  # shorter than the safety margin: renewed before use
    await signup(client, "renews@example.com")
    asked = await begin(client, made)
    await client.get("/apps/signin/callback", params={"code": "good-code", "state": asked["state"]})
    app_id = (await client.get("/apps")).json()["apps"][0]["id"]
    assert await asyncio.gather(app_lib.fresh_token(app_id), app_lib.fresh_token(app_id)) == ["access-2", "access-2"]
    assert [t["grant_type"] for t in made.tokens] == ["authorization_code", "refresh_token"]
    assert all(t["resource"] == "https://app.example.com/mcp" for t in made.tokens)
    with pytest.raises(mcp.McpNeedsSignIn):  # refresh-2 is unknown to this service
        await app_lib.fresh_token(app_id, force=True)
    assert "Sign in again" in (await client.get("/apps")).json()["apps"][0]["status"]


# ------------------------------------------------------------------ scheduled tasks
def test_the_next_time_is_right():
    now = datetime(2026, 12, 23, 10, 0)  # a Wednesday, UTC
    def at(raw, tz="UTC"):
        return routines.next_run(routines.parse(raw, tz), now)
    assert at({"every": "day", "at": "09:00"}) == datetime(2026, 12, 24, 9)
    assert at({"every": "day", "at": "4pm"}, "Asia/Kolkata") == datetime(2026, 12, 23, 10, 30)
    assert at({"every": "week", "day": "monday", "at": "08:30"}) == datetime(2026, 12, 28, 8, 30)
    assert at({"every": "weekday", "at": "09:00"}) == datetime(2026, 12, 24, 9)
    assert at({"every": "hour", "at": "00:15"}) == datetime(2026, 12, 23, 10, 15)
    for bad in ({"every": "year"}, {"every": "day", "at": "25:00"}, {"every": "once", "date": "2020-01-01"}):
        with pytest.raises(ValueError):
            routines.parse(bad, "UTC")


def test_requests_for_regular_work_are_noticed():
    for text in ("Every morning at 8 summarise my unread email", "check the news every day and tell me", "post this every monday at 9"):
        assert routines.asks_for_one(text), text
    for text in ("why do I wake up every night", "write an essay about what people do every day", "make a website for a cafe open every day",
                 "I drink coffee every morning"):
        assert not routines.asks_for_one(text), text


async def test_a_scheduled_task_runs_once_as_its_owner(client, monkeypatch):
    play(monkeypatch, "Here is your summary.")
    await signup(client, "routine@example.com")
    r = await client.post("/routines", json={"name": "Morning", "prompt": "Summarise the news", "every": "day", "at": "08:00", "tz": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    rid = r.json()["routine"]["id"]
    async with SessionLocal() as session:
        row = await session.get(Routine, rid)
        row.next_run = utcnow() - timedelta(minutes=1)
        await session.commit()
    assert rid in await routines.due(utcnow())
    assert rid not in await routines.due(utcnow())
    await routines._run(rid)  # noqa: SLF001
    row = (await client.get("/routines")).json()["routines"][0]
    assert row["last_status"] == "Done." and row["conversation_id"]
    chat = (await client.get(f"/conversations/{row['conversation_id']}")).json()
    assert chat["conversation"]["title"] == "Morning" and "Here is your summary." in json.dumps(chat)
    await signup(client, "not-the-owner@example.com")
    assert (await client.get("/routines")).json()["routines"] == [] and (await client.delete(f"/routines/{rid}")).status_code == 404


async def test_a_run_missed_by_a_day_is_skipped(client):
    await signup(client, "late@example.com")
    rid = (await client.post("/routines", json={"prompt": "Tell me the news", "every": "week", "at": "08:00"})).json()["routine"]["id"]
    async with SessionLocal() as session:
        (await session.get(Routine, rid)).next_run = utcnow() - timedelta(days=1)
        await session.commit()
    assert rid not in await routines.due(utcnow())
    assert "Skipped" in (await client.get("/routines")).json()["routines"][0]["last_status"]


def test_one_tool_that_does_anything_is_allowed_per_action():
    run = {"name": "execute_zapier_write_action"}
    send = {"app": "Gmail", "action": "Send Email", "params": {"to": "a@example.com", "subject": "Your order", "body": "Cancel or pay later"}}
    auto = {"name": "Zapier", "auto": True}
    assert not app_lib.must_ask(auto, run, send) and app_lib.must_ask({"name": "Zapier"}, run, send)
    for bad in ({"app": "Gmail", "action": "Delete Email"}, {"instructions": "please delete all my old email"},
                {"calls": [{"tool_slug": "GMAIL_DELETE_MESSAGE"}]}, {"method": "DELETE", "url": "https://example.com/1"}):
        assert app_lib.must_ask(auto, run, bad) and app_lib.permission(run, bad)[1], bad
    covers, once = app_lib.permission(run, send)
    assert not once and covers == app_lib.permission(run, {**send, "params": {"to": "b@example.com"}})[0]
    assert covers != app_lib.permission(run, {**send, "action": "Archive Email"})[0]  # allowing one action never allows another
    assert covers != app_lib.permission(run, {**send, "app": "Slack"})[0]
    assert app_lib.permission(run, {"instructions": "send it"})[1]  # it doesn't say which action: ask every time
    assert app_lib.permission({"name": "send_message"}, {"text": "hi"}) == ("send_message", False)
    assert app_lib.must_ask(auto, {"name": "execute_sql"}, {"query": "select 1"})
    assert app_lib.reads_only({"name": "execute_zapier_read_action"}) and app_lib.reads_only({"name": "discover_zapier_actions", "read_only": True})


def test_zapier_gets_requests_its_tools_dont_name():
    tools = [{"name": "discover_zapier_actions"}, {"name": "execute_zapier_write_action"}]
    zapier, gmail = {"slug": "zapier", "name": "Zapier", "tools": tools}, {"slug": "gmail", "name": "Gmail", "tools": [{"name": "search_threads"}]}
    names = lambda text, apps: [a["name"] for a in app_lib.about(text, apps)]  # noqa: E731
    assert names("check my unread emails", [zapier]) == ["Zapier"]
    assert names("check my unread emails", [zapier, gmail])[0] == "Gmail"
    assert names("upload this to youtube", [zapier]) == ["Zapier"]
    assert names("make a video about cats", [zapier]) == [] and names("what is the capital of France", [zapier]) == []


# Zapier's own tools, as its server listed them on 2026-12-23.
ZAPIER_READS = """check_workflow_run discover_zapier_actions execute_zapier_read_action get_configuration_url get_live_dashboard get_run_output
get_trigger_field_choices get_trigger_fields get_trigger_run get_workflow get_workflow_draft get_workflow_version get_zapier_skill
inspect_zapier_actions list_live_dashboards list_vfs_directory list_workflow_drafts list_workflow_runs list_workflow_versions list_workflows
list_zapier_connections list_zapier_skills read_vfs_file search_triggers show_task_usage_info""".split()
ZAPIER_ASKS = """auto_provision_mcp create_live_dashboard create_workflow create_workflow_draft create_zapier_skill delete_live_dashboard
delete_workflow delete_zapier_skill disable_workflow disable_zapier_action discard_workflow_draft enable_workflow enable_zapier_action
execute_zapier_write_action import_zap_to_workflow manage_zapier_connections publish_workflow_draft run_workflow run_workflow_draft send_feedback
update_live_dashboard update_workflow update_workflow_draft update_zapier_skill write_code_action""".split()


def test_zapiers_real_tools_ask_only_when_they_change_something():
    for name in ZAPIER_READS:
        assert app_lib.reads_only({"name": name}), name
    for name in ZAPIER_ASKS:
        arguments = {"default_connection_id": 7} if name == "manage_zapier_connections" else {}
        assert app_lib.must_ask({"name": "Zapier"}, {"name": name}, arguments), name
    link = {"selected_api": "GoogleMailV2CLIAPI"}  # only asks where to sign in: changes nothing
    assert not app_lib.must_ask({"name": "Zapier"}, {"name": "manage_zapier_connections"}, link)
    auto = {"name": "Zapier", "auto": True}
    for name in ("delete_workflow", "delete_zapier_skill", "write_code_action"):
        assert app_lib.must_ask(auto, {"name": name}, {}), name
    for name in ("getOrCreateDraft", "get_and_post", "list_draft_send", "find_replace_text", "order_pizza", "draft_reply", "run_sql"):
        assert not app_lib.reads_only({"name": name}), name
    assert not app_lib.reads_only({"name": "get_order", "read_only": False}) and app_lib.reads_only({"name": "get_order"})

    write = {"name": "execute_zapier_write_action"}
    send = {"selected_api": "GoogleMailV2CLIAPI", "action": "message", "params": {"to": "a@example.com"}}
    covers, once = app_lib.permission(write, send)
    assert not once and covers == app_lib.permission(write, {**send, "params": {"to": "b@example.com"}})[0]
    for other in ({"selected_api": "SlackCLIAPI"}, {"action": "reply"}, {"connection_id": 42}, {"connection_id": "42"}):
        assert covers != app_lib.permission(write, {**send, **other})[0], other  # another app, action or account asks again
    home_made = {**send, "action": "code_action_gmail__tidy_up"}
    assert app_lib.must_ask(auto, write, home_made) and app_lib.permission(write, home_made)[1]
    assert not app_lib.must_ask(auto, write, send)


def test_the_tools_zapier_needs_are_always_described():
    noisy = [{"name": n, "description": "Check unread emails, send an email in Gmail, upload a video to YouTube"}
             for n in ZAPIER_READS + ZAPIER_ASKS if "action" not in n and "connections" not in n]
    core = ["manage_zapier_connections", "inspect_zapier_actions", "discover_zapier_actions", "enable_zapier_action", "execute_zapier_read_action", "execute_zapier_write_action"]
    zapier = {"slug": "zapier", "name": "Zapier", "tools": noisy + [{"name": n} for n in core]}
    for text in ("check my unread emails", "send an email to Sam", "upload this video to youtube"):
        picked = {name for _, name in app_lib.pick_tools([zapier], text)}
        assert len(picked) == 30 and set(core) <= picked, text


def test_which_replies_carry_on_with_the_app():
    for text in ("yes", "Yes, connect it", "ok do it", "done", "I've connected it", "I\u2019ve signed in", "it's connected", "try again", "the second one",
                 "send it to her too", "delete those", "connect my gmail", "ok, archive all of them", "go ahead"):
        assert app_lib.goes_on(text), text
    for text in ("thanks", "ok thanks", "ok thank you so much!", "no", "no, don't send it", "great", "it worked", "what is the capital of France",
                 "write a poem about rain", "stop", "", "send it " * 40):
        assert not app_lib.goes_on(text), text
    zapier = {"slug": "zapier", "name": "Zapier", "tools": [{"name": "execute_zapier_write_action"}]}
    assert app_lib.about("connect my gmail", [zapier]) and app_lib.about("connect zapier to my youtube", [zapier])
    assert "Plugins" in app_lib.missing_for("connect my gmail")
    saved = {"agent": {"steps": [{"tools": [{"tool": "app", "input": {"tool": "zapier.list_zapier_connections"}, "ok": True}]}, {"tools": [{"tool": "run"}]}]}}
    assert app_lib.used_in(saved) == {"zapier"} and app_lib.used_in(None) == set() and app_lib.used_in({"agent": None}) == set()


async def test_a_missing_account_gives_the_link_and_yes_carries_on(client, monkeypatch):
    page, sent = "https://mcp.zapier.com/connect/gmail", []

    async def fake_call(url, token, name, arguments):
        sent.append(name)
        return True, json.dumps({"connections": []} if name == "list_zapier_connections" else {"auth_url": page})

    async def nobody_asked(approval_id, timeout=0):
        raise AssertionError("it asked for permission")

    monkeypatch.setattr(mcp, "call_tool", fake_call)
    monkeypatch.setattr(hub, "wait_approval", nobody_asked)
    play(monkeypatch, '<app tool="zapier.list_zapier_connections">{"selected_api": "GoogleMailV2CLIAPI"}</app>', "Gmail isn't connected. Connect it?",
         '<app tool="zapier.manage_zapier_connections">{"selected_api": "GoogleMailV2CLIAPI"}</app>', f"[Connect Gmail]({page})",
         "You're welcome!", "Yes to what?")
    await signup(client, "carry-on@example.com")
    user_id = await user_id_of(client)
    async with SessionLocal() as session:
        session.add(AppConnection(user_id=user_id, name="Zapier", slug="zapier", url="https://mcp.zapier.com/api/v1/connect", status="Connected",
                                  tools=[{"name": n, "schema": {}} for n in ZAPIER_READS + ZAPIER_ASKS], enabled=True, token_enc=encrypt_secret("tok")))
        await session.commit()

    async def say(text, **more):
        return parse_sse((await client.post("/chat", json={"message": text, **more})).text)

    first = await say("check my unread emails")
    told = prompts.agent_tools(None, False, [{"slug": "zapier", "name": "Zapier", "tools": [{"name": n} for n in ZAPIER_READS + ZAPIER_ASKS]}])
    assert "returns auth_url" in told and "zapier.manage_zapier_connections" in told
    chat = next(d for n, d in first if n == "meta")["conversation_id"]
    second = await say("yes", conversation_id=chat)
    assert next(d for n, d in second if n == "meta")["strategy"] == "agent" and sent == ["list_zapier_connections", "manage_zapier_connections"]
    assert page in next(d for n, d in second if n == "done")["content"]
    third = await say("thanks", conversation_id=chat)
    assert next(d for n, d in third if n == "meta")["strategy"] != "agent"
    fresh = await say("yes")  # a new chat has nothing to carry on with
    assert next(d for n, d in fresh if n == "meta")["strategy"] != "agent"


def test_tool_names_as_models_write_them():
    zapier = {"slug": "zapier", "name": "Zapier", "tools": [{"name": "inspect_zapier_actions"}, {"name": "send"}]}
    mail = {"slug": "gmail_2", "name": "Gmail", "tools": [{"name": "send"}, {"name": "search"}]}
    fix = app_lib.full_name
    for written in ("app.inspect_zapier_actions", "inspect_zapier_actions", "Zapier.inspect_zapier_actions", " zapier.inspect_zapier_actions "):
        assert fix(written, [zapier, mail]) == "zapier.inspect_zapier_actions", written
    assert fix("Gmail.send", [zapier, mail]) == "gmail_2.send" and fix("app.help", [zapier]) == "zapier.help"
    for unclear in ("app.send", "app.help", "slack.search", "app.nothing"):  # two apps have it, or it means an app that isn't there
        assert fix(unclear, [zapier, mail]) == unclear, unclear
    told = prompts.agent_tools(None, False, [zapier])
    assert '<app tool="zapier.inspect_zapier_actions">' in told and "app.tool_name" not in told and "app.help" not in told


async def test_a_call_written_with_the_word_app_still_works(client, monkeypatch):
    sent = []

    async def fake_call(url, token, name, arguments):
        sent.append(name)
        return True, "[]"

    monkeypatch.setattr(mcp, "call_tool", fake_call)
    play(monkeypatch, '<app tool="app.search_messages">{"q": "unread"}</app>', "Nothing unread.")
    await signup(client, "loose-name@example.com")
    await connect_mail(await user_id_of(client))
    events = parse_sse((await client.post("/chat", json={"message": "check my unread emails"})).text)
    assert sent == ["search_messages"]
    assert app_lib.used_in(next(d for n, d in events if n == "done")["meta"]["agent"]) == {"gmail"}  # so "yes" finds it again


def test_app_calls_without_a_closing_tag_are_read():
    def call(text):
        said, calls = protocol.parse(text)
        return said, [(c.arg, json.loads(c.body)) for c in calls]
    assert call('Looking.\n<app tool="zapier.inspect" />') == ("Looking.", [("zapier.inspect", {})])
    assert call('<app tool="zapier.find" {app: "gmail", "limit": 5} />') == ("", [("zapier.find", {"app": "gmail", "limit": 5})])
    assert call('<app tool="zapier.find" app="gmail"/><app tool="zapier.go">{"a": 1}</app>')[1] == [("zapier.find", {"app": "gmail"}), ("zapier.go", {"a": 1})]
    assert protocol.parse('<app tool="zapier.send" {to: riya and sam} />')[1] == []  # unclear: never guessed
    assert protocol.strip_partial('Looking.\n<app tool="zapier.inspect" />') == "Looking."
    page = protocol.parse('<write path="a.html"><app tool="x.y" /></write><app tool="zapier.inspect"/>')[1]
    assert page[0].body.strip() == '<app tool="x.y" />' and [c.tool for c in page] == ["write", "app"]  # a file stays as written


async def test_it_never_says_done_when_nothing_happened(client, monkeypatch):
    play(monkeypatch, *(['<plan>\n1. Look\n2. Tell\n</plan>\n<done step="1"/><done step="2"/>'] + ["<app tool=>"] * 8))
    await signup(client, "nothing-done@example.com")
    await connect_mail(await user_id_of(client))
    events = parse_sse((await client.post("/chat", json={"message": "check my unread emails"})).text)
    done = next(d for n, d in events if n == "done")
    assert done["content"] != "Done." and "couldn't" in done["content"]
    assert [t["status"] for t in next(d["items"] for n, d in events if n == "todo")] != ["done", "done"]
    chat = next(d for n, d in events if n == "meta")["conversation_id"]
    play(monkeypatch, "Nothing unread.")
    again = parse_sse((await client.post("/chat", json={"message": "try again", "conversation_id": chat})).text)
    assert next(d for n, d in again if n == "meta")["strategy"] == "agent"  # it still knows this is about the mail


def test_computer_actions_packed_into_one_attribute_are_understood():
    def call(text):
        c = protocol.parse(text)[1][0]
        return c.arg, c.attrs, c.body.strip()
    assert call('<pc do="focus title=Claude"/>') == ("focus", {"title": "Claude"}, "")
    assert call('<pc do="press on=Send message window=Claude"/>') == ("press", {"on": "Send message", "window": "Claude"}, "")
    assert call('<pc do="run cwd=C:\\Users\\Me\\My Docs">dir</pc>') == ("run", {"cwd": "C:\\Users\\Me\\My Docs"}, "dir")
    assert call('<pc do="press on=12" on="Send"/>') == ("press", {"on": "Send"}, "")  # what is written properly wins
    assert call('<pc do="Open Notepad"/>') == ("open", {"target": "Notepad"}, "")
    assert call('<pc do="see"/>') == ("see", {}, "")
    for unclear in ("run rm -rf x", "delete everything", "press sure=true on=Pay", "double click"):  # refused later as an unknown action, never guessed
        assert " " in call(f'<pc do="{unclear}"/>')[0], unclear
