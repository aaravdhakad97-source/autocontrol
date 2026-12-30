"""Pictures and videos without a picture or video model: the SVG drawing, the storyboard and Lumisk's own renderer,
Cloudflare's free picture model, and jobs said for later ("tomorrow at 9 ...")."""
from __future__ import annotations

import base64
import io
import json
from dataclasses import replace

import httpx
import pytest
from PIL import Image

from app import credits, routines
from app.db import SessionLocal
from app.engine import media_make as mm
from app.engine.strategies import media_follow_up
from app.routes.chat import spoken_weights
from app.providers.catalog import CLOUD_BY_ID
from app.providers.openai_compat import OpenAICompatAdapter

from test_api import parse_sse, signup


# ------------------------------------------------------------------ the SVG a text model draws
def test_a_drawing_keeps_its_shapes_and_loses_anything_that_could_run():
    raw = ('Here it is: <svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)" width="800" height="javascript:1">'
           '<script>alert(1)</script><style>@import url(http://x)</style>'
           '<defs><linearGradient id="g"><stop offset="0" stop-color="#e9b44c"/></linearGradient></defs>'
           '<a href="javascript:alert(1)"><rect width="10" height="10"/></a>'
           '<circle r="5" fill="url(#g)" onclick="steal()"/><image href="https://tracker.example/x.png"/>'
           '<foreignObject><div>hi</div></foreignObject><use href="https://evil.example/a.svg#x"/><use href="#g"/>'
           '<rect style="fill:url(https://x.example/a)" width="2" fill="url(https://x.example/b)"/></svg> Enjoy!')
    out = mm.clean_svg(raw)
    for bad in ("script", "onload", "onclick", "javascript", "foreignObject", "tracker", "evil", "x.example", "<a ", "@import", "<style"):
        assert bad not in out, bad
    assert 'fill="url(#g)"' in out and "<circle" in out and "linearGradient" in out and 'href="#g"' in out
    assert 'width="800"' in out and 'height=' not in out.split(">")[0].replace('height="10"', "")
    assert 'viewBox="0 0 1024 1024"' in out


@pytest.mark.parametrize("raw", [
    "I can't draw that.",
    '<!DOCTYPE svg [<!ENTITY a "lol">]><svg xmlns="http://www.w3.org/2000/svg"><text>&a;</text></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',  # nothing left to see
    "<svg><rect></svg>",  # broken
])
def test_answers_that_are_not_safe_pictures_are_refused(raw):
    with pytest.raises(mm.NotAPicture):
        mm.clean_svg(raw)


# ------------------------------------------------------------------ the storyboard and the renderer
def test_a_storyboard_is_checked_and_kept_short():
    plan = json.dumps({"title": "Rain", "size": "huge", "scenes": [
        {"text": "One", "seconds": 50, "colors": ["red", "#00ff00"], "accent": "#123456", "motion": "explode"},
        {"text": "", "seconds": 3},  # no words: dropped
        {"text": "Two " * 40, "seconds": "abc", "picture": "a rainy street"},
    ] + [{"text": f"S{i}", "seconds": 8} for i in range(12)]})
    board = mm.parse_storyboard("Sure! ```json\n" + plan + "\n```", "a reel about rain")
    assert board.size == "portrait"  # a reel, and "huge" isn't a size
    assert len(board.scenes) <= mm.MAX_SCENES and board.seconds <= mm.MAX_SECONDS + 0.01
    first, second = board.scenes[0], board.scenes[1]
    assert first.colors == ("#1f2a44", "#00ff00") and first.accent == "#123456" and first.motion == "zoom"
    assert len(second.text) <= 80 and second.picture == "a rainy street"


def test_no_usable_plan_still_makes_a_video():
    board = mm.parse_storyboard("Sorry, I can't help with that.", "a video about my cafe")
    assert board.size == "landscape" and len(board.scenes) == 2 and "cafe" in board.scenes[0].text


def test_frames_are_drawn_and_a_webp_is_made_without_ffmpeg():
    board = mm.Storyboard(title="T", size="square", scenes=[
        mm.Scene(text="Hello there", sub="a short line", seconds=1.5, motion="slide"),
        mm.Scene(text="Bye", seconds=1.5, motion="fade", background=Image.new("RGB", (300, 200), (200, 40, 40)))])
    frame = mm.Renderer(board).frame(0, 0.5)
    assert frame.size == mm.SIZES["square"] and len(set(frame.getdata())) > 50  # words and a gradient, not a flat colour
    data, mime = mm.render(board, ffmpeg="")
    assert mime == "image/webp"
    with Image.open(io.BytesIO(data)) as webp:  # frames that look the same are merged into one
        assert webp.is_animated and webp.n_frames >= 8


@pytest.mark.skipif(mm.ffmpeg_path() is None, reason="ffmpeg isn't installed here")
def test_with_ffmpeg_it_is_an_mp4():
    board = mm.Storyboard(title="T", scenes=[mm.Scene(text="Hi", seconds=1.5)])
    data, mime = mm.render(board)
    assert mime == "video/mp4" and data[4:8] == b"ftyp"


def test_videos_get_a_quiet_track_made_by_code():
    import wave
    for mood in mm.MUSIC:
        tune = wave.open(io.BytesIO(mm.music(5, mood)))
        assert tune.getframerate() == mm.RATE and abs(tune.getnframes() / mm.RATE - 5) < 0.01
        samples = memoryview(tune.readframes(tune.getnframes())).cast("h")
        assert samples[0] == 0 and samples[-1] == 0  # fades in and out
        assert 0.05 < max(abs(s) for s in samples) / 32767 < 0.6  # heard, never clipped
    assert mm.parse_storyboard('{"music": "upbeat", "scenes": [{"text": "Go"}]}', "x").music == "upbeat"
    assert mm.parse_storyboard('{"music": "loud jazz", "scenes": [{"text": "Go"}]}', "x").music == "calm"
    assert mm.parse_storyboard('{"scenes": [{"text": "Go"}]}', "a silent video").music == "none"


def test_an_mp4_has_the_music_on_it():
    board = mm.Storyboard(title="T", scenes=[mm.Scene(text="Hi", seconds=1.5)], music="calm")
    data, mime = mm.render(board)
    assert mime == "video/mp4" and b"mp4a" in data  # an AAC sound track
    quiet = mm.Storyboard(title="T", scenes=[mm.Scene(text="Hi", seconds=1.5)], music="none")
    assert b"mp4a" not in mm.render(quiet)[0]


def test_frames_show_how_far_the_video_has_got():
    board = mm.Storyboard(title="T", scenes=[mm.Scene(text="Hi", seconds=2, accent="#e9b44c"),
                                            mm.Scene(text="Bye", seconds=2, accent="#e9b44c")])
    r = mm.Renderer(board)
    early, late = r.frame(0, 0.1), r.frame(1, 0.8)
    w, h = early.size
    assert late.getpixel((int(w * 0.8), h - 2))[0] > 200 and early.getpixel((int(w * 0.8), h - 2))[0] < 200


def test_a_change_to_the_last_picture_or_video_is_spotted():
    url = "/api/engine/media/" + "a" * 32
    chat = [{"role": "user", "content": "make a short video about the monsoon"},
            {"role": "assistant", "content": f"![Rain]({url}.mp4)"},
            {"role": "user", "content": "make it portrait"},
            {"role": "assistant", "content": f"![Rain]({url}.mp4)"}]
    assert media_follow_up(chat, "use blue colours") == ("video", "- make a short video about the monsoon\n- make it portrait")
    assert media_follow_up(chat, "shorter please") is not None
    pic = [{"role": "user", "content": "draw a cat"}, {"role": "assistant", "content": f"![Cat]({url}.png)"}]
    assert media_follow_up(pic, "make it orange") == ("image", "- draw a cat")
    assert media_follow_up(pic, "what is the capital of france") is None
    words = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello!"}]
    assert media_follow_up(words, "make it shorter") is None  # the last answer was words: a normal reply


def test_spoken_questions_lean_to_fast_models():
    w = spoken_weights({"quality": 0.5, "reliability": 0.2, "speed": 0.15, "cost": 0.15})
    assert abs(sum(w.values()) - 1) < 0.01 and w["speed"] > 0.25 and w["quality"] < 0.5


async def test_asking_for_a_video_makes_one(client):
    user = await signup(client, "filmmaker@example.com")
    async with SessionLocal() as session:  # room for two videos
        await credits.grant(session, user["id"], 100, "test")
        await session.commit()
    r = await client.post("/chat", json={"message": "Make a short video about the monsoon"})
    assert r.status_code == 200, r.text
    events = parse_sse(r.text)
    video = next(d for n, d in events if n == "video")
    got = await client.get(video["url"].replace("/api/engine", ""))
    assert got.status_code == 200 and got.headers["content-type"] in ("video/mp4", "image/webp")
    done = next(d for n, d in events if n == "done")
    assert done["meta"]["strategy"] == "video" and video["url"] in done["content"]

    r = await client.post("/chat", json={"message": "make it portrait", "conversation_id": done["conversation_id"]})
    events = parse_sse(r.text)
    again = next(d for n, d in events if n == "video")  # made again, not answered in words
    assert again["url"] != video["url"]
    assert next(d for n, d in events if n == "done")["meta"]["strategy"] == "video"


# ------------------------------------------------------------------ Cloudflare's free picture model
async def test_cloudflare_pictures_use_workers_ai_own_endpoint():
    seen = {}
    jpeg = io.BytesIO(); Image.new("RGB", (8, 8), (1, 2, 3)).save(jpeg, "JPEG")

    def answer(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"result": {"image": base64.b64encode(jpeg.getvalue()).decode()}, "success": True})

    spec = replace(CLOUD_BY_ID["cloudflare"], base_url="https://api.cloudflare.com/client/v4/accounts/abc/ai/v1")
    model = next(m for m in spec.models if "image_gen" in m.capabilities)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        image = await OpenAICompatAdapter(spec, http).generate_image(model, "a red fox", "test-token")
    assert seen["url"] == "https://api.cloudflare.com/client/v4/accounts/abc/ai/run/@cf/black-forest-labs/flux-1-schnell"
    assert seen["body"]["prompt"] == "a red fox" and seen["body"]["steps"] >= 4 and seen["auth"] == "Bearer test-token"
    assert image.mime == "image/jpeg" and image.data == jpeg.getvalue()


# ------------------------------------------------------------------ jobs said for later
@pytest.mark.parametrize("text,wanted", [
    ("tomorrow at 9 open youtube", True),
    ("tonight at 8 make a video about the match", True),
    ("in 2 hours check my email", True),
    ("every morning at 9 tell me the weather", True),
    ("tell me the weather tomorrow at 9", False),  # a forecast, not a job
    ("tomorrow what is the weather", False),
    ("write a story that starts tomorrow at 9", False),
])
def test_jobs_for_later_are_scheduled(text, wanted):
    assert routines.asks_for_one(text) is wanted
