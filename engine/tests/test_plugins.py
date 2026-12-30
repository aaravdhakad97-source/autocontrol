"""Plugins: calculator safety, the SSRF guard, page reading, search providers, the API and chat wiring."""
from __future__ import annotations

import ipaddress
import json
from datetime import datetime, timezone

import httpx
import pytest

from app import web
from app.engine import plugins
from app.engine.classifier import Classification
from app.engine.context import ChatContext
from app.plans import PLANS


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


async def signup(client, email="plugins@example.com"):
    r = await client.post("/auth/signup", json={"email": email, "password": "correct horse battery", "name": "P"})
    assert r.status_code == 200, r.text
    return r.json()


def _ctx(prompt: str, intent: str = "chat", history=None) -> ChatContext:
    return ChatContext(
        task_id="t", user_id="u", is_guest=False, is_admin=False, plan=PLANS["free"], conversation_id="c",
        user_message_id="m", prompt=prompt, history=history or [], attachments=[],
        classification=Classification(intent, "medium", 0.9, "heuristic"), strategy="single",
        tiers=frozenset({"free"}), weights={"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15},
    )


# --------------------------------------------------------------------- calculator
@pytest.mark.parametrize("expression,expected", [
    ("2 + 3 * 4", 14), ("(2 + 3) * 4", 20), ("2 ** 10", 1024), ("7 / 2", 3.5), ("sqrt(144)", 12.0),
    ("-3 + 5", 2), ("pi * 2", 6.283185307179586), ("factorial(10)", 3628800), ("log(8, 2)", 3.0),
])
def test_calculator_evaluates(expression, expected):
    assert plugins.evaluate(expression) == pytest.approx(expected)


@pytest.mark.parametrize("hostile", [
    "__import__('os').system('echo hi')", "().__class__", "open('x')", "[1, 2]", "a + 1", "9 ** 9 ** 9",
    "10 ** 100000", "factorial(100000)", "exp(10000)", "lambda: 1", "'a' * 5", "True + 1", "1 if 1 else 2",
    "x.y", "-" * 60 + "1",
])
def test_calculator_refuses_anything_but_math(hostile):
    with pytest.raises(plugins.CalcError):
        plugins.evaluate(hostile)


def test_calculations_found_in_messages():
    found = dict(plugins.calculations("What is 23*17 + 4? Also 2^10 please"))
    assert found["23*17 + 4"] == "395"
    assert found["2^10"] == "1024"
    assert dict(plugins.calculations("calculate 15% of 2,400"))["(15/100)*2400"] == "360"
    assert dict(plugins.calculations("what's 1234567 x 89"))["1234567 x 89"] == "109876463 (109,876,463)"
    assert plugins.calculations("compute 1/0") == [("1/0", "undefined (division by zero)")]


@pytest.mark.parametrize("message", [
    "We need 5-10 people for the 2023-2024 season", "Our support is 24/7 and the screen is 1920*1080",
    "Meet on 2026-12-09 at 10:30", "Solve 2x+3=7", "fix: x = a*b + 1",
])
def test_calculator_stays_quiet_on_non_requests(message):
    assert plugins.calculations(message) == []


def test_huge_numbers_are_summarised():
    text = plugins.format_number(2 ** 4000)
    assert "digits" in text and len(text) < 60


# --------------------------------------------------------------------- clock
def test_clock_uses_the_browser_time_zone():
    now = datetime(2026, 12, 9, 14, 5, tzinfo=timezone.utc)
    block = plugins.clock_block("Asia/Kolkata", now)
    assert "Wednesday, 09 December 2026, 19:35" in block and "Asia/Kolkata" in block and "UTC+05:30" in block
    assert "UTC" in plugins.clock_block("Not/AZone", now)


# --------------------------------------------------------------------- SSRF guard
@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",
                                "100.64.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "2002:7f00:1::1", "224.0.0.1"])
def test_private_addresses_are_never_public(ip):
    assert not web.is_public_ip(ipaddress.ip_address(ip))


def test_public_addresses_are_public():
    assert web.is_public_ip(ipaddress.ip_address("93.184.215.14"))
    assert web.is_public_ip(ipaddress.ip_address("2606:4700:4700::1111"))


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com/x", "http://localhost/", "http://127.0.0.1/admin", "http://[::1]/",
    "http://169.254.169.254/latest/meta-data/", "http://intranet/", "http://printer.local/", "http://example.com:8080/",
    "http://user:pass@example.com/", "https://db.internal/",
])
async def test_fetch_refuses_private_or_odd_urls(url):
    with pytest.raises(web.FetchError):
        await web.fetch_page(url)


async def test_dns_answers_pointing_inside_are_refused(monkeypatch):
    async def fake_getaddrinfo(host, port, **_):
        return [(2, 1, 6, "", ("10.0.0.7", port))]

    import asyncio
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(web.FetchError, match="private network"):
        await web.resolve_public("rebind.example.com", 443)


def _transport(routes: dict[str, httpx.Response]):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return routes.get(request.headers["host"] + request.url.path, httpx.Response(404))

    return httpx.MockTransport(handler), seen


async def _patch_dns(monkeypatch, mapping: dict[str, str]):
    async def fake_resolve(host, port):
        ip = mapping.get(host)
        if ip is None or not web.is_public_ip(ipaddress.ip_address(ip)):
            raise web.FetchError("That link points to a private network, so it can't be read.")
        return ip

    monkeypatch.setattr(web, "resolve_public", fake_resolve)


async def test_reads_a_page_through_the_checked_address(monkeypatch):
    await _patch_dns(monkeypatch, {"news.example.com": "93.184.215.14"})
    html = ("<html><head><title>Big news</title><script>steal()</script><style>p{}</style></head><body><nav>Menu</nav>"
            "<h1>Headline</h1><p>First paragraph.</p><ul><li>One</li><li>Two</li></ul><footer>(c)</footer></body></html>")
    transport, seen = _transport({"news.example.com/story": httpx.Response(200, html=html)})
    async with httpx.AsyncClient(transport=transport) as client:
        page = await web.fetch_page("https://news.example.com/story", client)
    assert page.title == "Big news"
    assert "# Headline" in page.text and "First paragraph." in page.text and "- One" in page.text
    assert "steal" not in page.text and "Menu" not in page.text and "(c)" not in page.text
    assert seen[0].url.host == "93.184.215.14"  # connected to the address that was checked
    assert seen[0].extensions.get("sni_hostname") == "news.example.com"  # TLS still verifies the real name


async def test_redirects_into_the_private_network_are_refused(monkeypatch):
    await _patch_dns(monkeypatch, {"short.example.com": "93.184.215.14", "evil.example.com": "10.0.0.5"})
    transport, _ = _transport({
        "short.example.com/x": httpx.Response(302, headers={"location": "http://evil.example.com/admin"}),
    })
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(web.FetchError, match="private network"):
            await web.fetch_page("https://short.example.com/x", client)


async def test_binary_downloads_are_not_read(monkeypatch):
    await _patch_dns(monkeypatch, {"files.example.com": "93.184.215.14"})
    transport, _ = _transport({"files.example.com/a.zip": httpx.Response(200, content=b"PK..", headers={"content-type": "application/zip"})})
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(web.FetchError, match="isn't a web page"):
            await web.fetch_page("https://files.example.com/a.zip", client)


def test_urls_are_found_without_trailing_punctuation():
    text = "See https://en.wikipedia.org/wiki/Python_(programming_language). and (https://example.com/a), ok"
    assert web.find_urls(text) == ["https://en.wikipedia.org/wiki/Python_(programming_language)", "https://example.com/a"]


# --------------------------------------------------------------------- search
@pytest.mark.parametrize("provider,env_name", [("tavily", "TAVILY_API_KEY"), ("brave", "BRAVE_SEARCH_API_KEY"),
                                               ("serper", "SERPER_API_KEY")])
async def test_each_search_provider_is_parsed(monkeypatch, provider, env_name):
    for _, var in web.SEARCH_PROVIDERS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv(env_name, "test-key")
    bodies = {
        "tavily": {"results": [{"title": "A", "url": "https://a.example/1", "content": "alpha"}]},
        "brave": {"web": {"results": [{"title": "<strong>A</strong>", "url": "https://a.example/1", "description": "al<b>pha</b>"}]}},
        "serper": {"organic": [{"title": "A", "link": "https://a.example/1", "snippet": "alpha"}]},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert "test-key" in (request.headers.get("authorization", "") + request.headers.get("x-subscription-token", "")
                              + request.headers.get("x-api-key", ""))
        return httpx.Response(200, json=bodies[provider])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        name, results = await web.search("alpha news", client)
    assert name == provider
    assert [(r.title, r.url, r.snippet) for r in results] == [("A", "https://a.example/1", "alpha")]


def test_search_triggers():
    assert plugins.wants_search(_ctx("what's the latest news about the Mars mission?"), [])
    assert plugins.wants_search(_ctx("search the web for vegan restaurants in Pune"), [])
    assert plugins.wants_search(_ctx("compare these sources", intent="research"), [])
    assert not plugins.wants_search(_ctx("write me a poem about rain"), [])
    assert not plugins.wants_search(_ctx("fix the latest version of my function", intent="code"), [])
    assert not plugins.wants_search(_ctx("summarize https://example.com/post"), ["https://example.com/post"])


def test_short_follow_ups_search_with_the_earlier_question():
    ctx = _ctx("and yesterday?", history=[{"role": "user", "content": "Bitcoin price today"},
                                          {"role": "assistant", "content": "..."}])
    assert plugins.search_query(ctx) == "Bitcoin price today and yesterday?"


# --------------------------------------------------------------------- API and chat
async def test_plugins_api_lists_and_toggles(client):
    await signup(client)
    r = await client.get("/plugins")
    assert r.status_code == 200
    listed = {p["id"]: p for p in r.json()["plugins"]}
    assert listed["calculator"]["enabled"] and listed["calculator"]["available"]
    assert listed["code_runner"]["coming_soon"] and not listed["code_runner"]["available"]
    r = await client.put("/plugins/calculator", json={"enabled": False})
    assert {p["id"]: p["enabled"] for p in r.json()["plugins"]}["calculator"] is False
    assert {p["id"]: p["enabled"] for p in (await client.get("/plugins")).json()["plugins"]}["calculator"] is False
    assert (await client.put("/plugins/code_runner", json={"enabled": True})).status_code == 400
    assert (await client.put("/plugins/nope", json={"enabled": True})).status_code == 404


async def test_guests_can_see_but_not_change_plugins(client):
    await client.post("/auth/guest")
    assert (await client.get("/plugins")).json()["editable"] is False
    assert (await client.put("/plugins/clock", json={"enabled": False})).status_code == 403


async def test_chat_runs_plugins_and_returns_sources(client, monkeypatch):
    await signup(client, "plugin-chat@example.com")
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")

    async def fake_search(query, http, count=6):
        return "tavily", [web.SearchResult("Mission update", "https://news.example/mars", "The rover landed.")]

    monkeypatch.setattr(web, "search", fake_search)
    r = await client.post("/chat", json={"message": "What's the latest news on the Mars rover? Also what is 12*12+1?",
                                         "tz": "Asia/Kolkata"})
    events = parse_sse(r.text)
    done = next(data for name, data in events if name == "done")
    meta = done["meta"]
    assert meta["sources"] == [{"n": 1, "title": "Mission update", "url": "https://news.example/mars", "kind": "search"}]
    assert set(meta["tools"]) >= {"web_search", "calculator"}
    steps = [d["text"] for n, d in events if n == "thinking" and d.get("stage") == "plugin"]
    assert any("Searching the web" in s for s in steps) and any("12*12+1 = 145" in s for s in steps)
    assert "Plugins ran before this answer" in done["content"]  # reached the (simulated) model


async def test_switched_off_plugins_do_not_run(client, monkeypatch):
    await signup(client, "plugin-off@example.com")
    await client.put("/plugins/calculator", json={"enabled": False})
    r = await client.post("/chat", json={"message": "what is 12*12+1?"})
    done = next(data for name, data in parse_sse(r.text) if name == "done")
    assert "tools" not in done["meta"]
