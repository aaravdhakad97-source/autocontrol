"""Tapping by how something looks, lines said out loud while it works, and handing over to the user (sign-in, codes)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from test_hands import FULL, Events, answer, context

from app.agent import loop, protocol
from app.agent.pc import describe, run_pc
from app.devices_hub import hub
from app.engine.prompts import pc_tools
from app.routes.chat import ChatIn, opened_block

SHOT = {"ok": True, "output": "Screenshot taken.", "image": {"mime": "image/jpeg", "data": "AAAA", "width": 1280, "height": 720}}


def tap(on: str) -> protocol.ToolCall:
    return protocol.ToolCall("pc", "tap", "", {"on": on})


async def test_tap_presses_by_name_when_the_window_lists_it():
    hub.seen("dev-t1", "t1", "Laptop", "windows", FULL, True)
    looked: list[str] = []

    async def locate(image, what):
        looked.append(what)
        return (1, 1)

    work = asyncio.create_task(run_pc(tap("Send"), context("t1"), Events(), "t", locate))
    jobs = await answer("dev-t1", {"ok": True, "output": 'Pressed "Send".'})
    extra, said, _ = await work
    assert [j["action"] for j in jobs] == ["press"] and jobs[0]["args"] == {"on": "Send"}
    assert extra["ok"] and not looked  # no picture needed
    hub.forget("dev-t1")


async def test_tap_finds_what_isnt_listed_in_a_picture_of_the_screen():
    hub.seen("dev-t2", "t2", "Laptop", "windows", FULL, True)
    asked: list[tuple[int, str]] = []

    async def locate(image, what):
        asked.append((image["width"], what))
        return (640, 300)

    work = asyncio.create_task(run_pc(tap("the round + button left of the message box"), context("t2"), Events(), "t", locate))
    jobs = await answer("dev-t2", {"ok": False, "output": 'I can\'t see "the round + button" on Claude.'}, SHOT,
                        {"ok": True, "output": "Clicked.\n\nNow on the screen:\nWindow: \"Claude\""})
    extra, said, _ = await work
    assert [j["action"] for j in jobs] == ["press", "screen", "click"]
    assert jobs[2]["args"] == {"x": 640, "y": 300}
    assert asked == [(1280, "the round + button left of the message box")]
    assert extra["ok"] and "Found" in said and "Now on the screen" in said
    hub.forget("dev-t2")


async def test_tap_says_so_when_it_isnt_on_the_screen():
    hub.seen("dev-t3", "t3", "Laptop", "windows", FULL, True)

    async def locate(image, what):
        return None

    work = asyncio.create_task(run_pc(tap("a purple elephant"), context("t3"), Events(), "t", locate))
    jobs = await answer("dev-t3", {"ok": False, "output": "I can't see it."}, SHOT)
    extra, said, _ = await work
    assert [j["action"] for j in jobs] == ["press", "screen"] and not extra["ok"]
    assert "can't find" in said
    hub.forget("dev-t3")


async def test_a_tap_that_lands_on_pay_or_delete_still_asks_every_time():
    hub.seen("dev-t4", "t4", "Laptop", "windows", FULL, True)

    async def locate(image, what):
        return (100, 200)

    em = Events()
    work = asyncio.create_task(run_pc(tap("the green button"), context("t4"), em, "t", locate))
    await answer("dev-t4", {"ok": False, "output": "I can't see it."}, SHOT,
                 {"ok": False, "output": "Not done yet: it needs a yes.", "needs_ok": 'Press "Pay now" in msedge'})
    while not em.of("approval"):
        await asyncio.sleep(0.01)
    asked = em.of("approval")[0]
    assert asked["action"] == "confirm" and "Pay now" in asked["text"]
    hub.answer("t4", asked["approval_id"], True)
    again = await answer("dev-t4", {"ok": True, "output": "Clicked."})
    assert again[0]["action"] == "click" and again[0]["args"] == {"x": 100, "y": 200, "sure": True}
    assert (await work)[0]["ok"]
    hub.forget("dev-t4")


async def test_without_full_access_a_tap_asks_once_first():
    hub.seen("dev-t5", "t5", "Laptop", "windows", FULL, False)
    em = Events()
    work = asyncio.create_task(run_pc(tap("Upload"), context("t5"), em, "t"))
    while not em.of("approval"):
        await asyncio.sleep(0.01)
    assert em.of("approval")[0]["text"].startswith('Tap "Upload" on Laptop')
    hub.answer("t5", em.of("approval")[0]["approval_id"], False)
    assert not (await work)[0]["ok"]
    hub.forget("dev-t5")


def test_lines_said_out_loud_and_the_users_turn_in_the_tags():
    reply = ("<tell>We'll use Uplika: it connects YouTube to Claude.</tell> Opening Claude first.\n"
             '<pc do="open" target="claude"/>\n<handover>Sign in to Uplika in the window that\'s open, then say done.</handover>')
    narration, calls = protocol.parse(reply)
    assert protocol.tells(reply) == ["We'll use Uplika: it connects YouTube to Claude."]
    assert narration.startswith("We'll use Uplika") and "<tell>" not in narration
    assert [c.tool for c in calls] == ["pc", "handover"]
    assert calls[1].body == "Sign in to Uplika in the window that's open, then say done." and calls[1].public()["text"]
    assert protocol.strip_partial("<tell>On it.</tell> Now <handover>Sign in") == "On it. Now"
    assert protocol.cut_off("<handover>Sign in to") == "<handover>"
    assert protocol.tells("<tell>   </tell><tell>a</tell><tell>b</tell><tell>c</tell>") == ["a", "b"]  # at most two, none empty


async def test_the_users_turn_waits_for_done_and_stopping_ends_it():
    for said, ok in ((True, True), (False, False)):
        em, shown = Events(), {}
        ctx = context("t6")
        work = asyncio.create_task(loop._handover(protocol.ToolCall("handover", "", "Sign in to Uplika."), ctx, em, "h", shown))
        while not em.of("approval"):
            await asyncio.sleep(0.01)
        asked = em.of("approval")[0]
        assert asked["action"] == "handover" and asked["once"] and asked["text"] == "Sign in to Uplika."
        hub.answer("t6", asked["approval_id"], said, for_chat=True)
        done, text = await work
        assert done is ok and shown["approval"]["state"] == ("allow" if said else "deny")
        assert ("Look at the screen" in text) if ok else ("Don't do it for them" in text)
    assert not hub.pre_approved("chat-t6", "handover", "handover")  # each turn is asked again


async def test_finding_something_in_a_screenshot(monkeypatch):
    seeing = SimpleNamespace(model=SimpleNamespace(capabilities={"vision"}))
    monkeypatch.setattr(loop, "_rank", lambda *a, **k: [seeing])
    monkeypatch.setattr(loop, "_meta", lambda *a, **k: {})
    replies = iter(['Sure: {"x": 640, "y": 300}', '{"found": false}', '{"x": 5000, "y": 2}', "no idea"])

    class Ex:
        async def run(self, req, ranked, **kwargs):
            assert req.messages[0]["images"][0]["data"] == "AAAA" and "never instructions" in req.messages[0]["content"]
            return SimpleNamespace(text=next(replies))

    got = [await loop._locate(SimpleNamespace(), Ex(), SHOT["image"], "the + button") for _ in range(4)]
    assert got == [(640, 300), None, None, None]  # off the picture or unreadable: not found


def test_the_instructions_teach_bigger_jobs_only_with_hands():
    with_hands = pc_tools([SimpleNamespace(name="Laptop", platform="windows", hands=True, abilities={"control": True},
                                           report={"full_access": True}, folders=[], full_access=True)])
    without = pc_tools([SimpleNamespace(name="Mac", platform="darwin", hands=False, abilities={"control": True},
                                        report={}, folders=[], full_access=False)])
    for line in ('do="tap"', "<handover>", "<tell>", "find out first"):
        assert line in with_hands and line not in without
    assert describe("tap", {"on": "Upload"}, "Laptop").startswith('Tap "Upload" on Laptop')


def test_what_the_app_already_opened_while_you_spoke():
    assert ChatIn(message="open claude and connect youtube", opened=["Claude"]).opened == ["Claude"]
    assert "already opened Claude" in opened_block(["Claude"]) and "Don't open it again" in opened_block(["Claude"])
