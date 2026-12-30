"""Pictures and videos made with code, for when no picture or video model can make them.

* A picture: a text model draws it as SVG. Only shapes, text and gradients are kept (no scripts, links or outside
  files), so it is safe to show. The media route also serves SVG with a policy that blocks scripts.
* A video: a text model writes a storyboard as JSON (scenes with words, colours and a movement). Lumisk's own code
  below draws every frame with Pillow and joins them with ffmpeg into an MP4. Without ffmpeg it makes an animated
  WebP instead. Pictures from a picture model can be the backgrounds of the scenes.

Nothing the model writes is ever run: it only gives data (the SVG and the storyboard) that this code checks and draws.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# --------------------------------------------------------------------------- SVG

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
_ELEMENTS = {"svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
             "text", "tspan", "lineargradient", "radialgradient", "stop", "clippath", "mask", "pattern", "symbol", "use",
             "filter", "fegaussianblur", "feoffset", "feblend", "fecolormatrix", "femerge", "femergenode", "feflood",
             "fecomposite", "fedropshadow"}
_ATTRS = {"id", "class", "viewbox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
          "fx", "fy", "d", "points", "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity",
          "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "stroke-miterlimit", "opacity",
          "transform", "offset", "stop-color", "stop-opacity", "gradientunits", "gradienttransform", "spreadmethod",
          "font-family", "font-size", "font-weight", "font-style", "text-anchor", "dominant-baseline", "letter-spacing",
          "clip-path", "clip-rule", "mask", "patternunits", "patterncontentunits", "preserveaspectratio", "style",
          "filter", "stddeviation", "dx", "dy", "in", "in2", "result", "mode", "values", "type", "flood-color",
          "flood-opacity", "operator", "k1", "k2", "k3", "k4", "href", "xmlns", "version", "role", "aria-label",
          "maskunits", "maskcontentunits", "clippathunits", "filterunits", "primitiveunits", "lengthadjust",
          "textlength", "paint-order", "vector-effect", "shape-rendering", "color"}
_BAD_STYLE = re.compile(r"url\s*\(\s*['\"]?\s*(?!#)|expression|javascript:|@import|behavior|-moz-binding", re.I)
_BAD_VALUE = re.compile(r"javascript:|data:|vbscript:", re.I)
MAX_SVG = 200_000


class NotAPicture(ValueError):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def clean_svg(text: str) -> str:
    """Only the drawing: no scripts, events, outside links or files, foreign content or entities."""
    found = re.search(r"<svg\b[\s\S]*</svg>", text or "", re.I)
    if not found:
        raise NotAPicture("no <svg> in the answer")
    raw = found.group(0)
    if len(raw) > MAX_SVG or re.search(r"<!(?:DOCTYPE|ENTITY)", raw, re.I):
        raise NotAPicture("too big, or it declares entities")
    try:  # entities were refused above, and this parser never fetches outside files
        root = ET.fromstring(raw)  # noqa: S314
    except ET.ParseError as exc:
        raise NotAPicture(f"not valid SVG: {exc}") from None
    if _local(root.tag) != "svg":
        raise NotAPicture("the outer element isn't <svg>")

    def tidy(el: ET.Element) -> None:
        for child in list(el):
            if not isinstance(child.tag, str) or _local(child.tag) not in _ELEMENTS:
                el.remove(child)
                continue
            tidy(child)
        for name in list(el.attrib):
            key = _local(name)
            value = el.attrib[name]
            if key not in _ATTRS or key.startswith("on") or _BAD_VALUE.search(value):
                del el.attrib[name]
            elif key == "href" and not value.startswith("#"):
                del el.attrib[name]  # <use> may point inside the picture only
            elif key == "style" and _BAD_STYLE.search(value):
                del el.attrib[name]
            elif "url(" in value and not re.fullmatch(r"\s*url\(\s*#[\w-]+\s*\)\s*", value):
                del el.attrib[name]
        el.tag = f"{{{SVG_NS}}}{el.tag.rsplit('}', 1)[-1]}"  # its own name, in the SVG namespace

    tidy(root)
    for name in list(root.attrib):  # keep the size: a picture without one shows tiny
        if _local(name) in ("width", "height") and not re.fullmatch(r"[\d.]+(?:px)?", root.attrib[name]):
            del root.attrib[name]
    if not any(_local(n) == "viewbox" for n in root.attrib):
        root.set("viewBox", "0 0 1024 1024")
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    out = ET.tostring(root, encoding="unicode")
    if not re.search(r"<(path|rect|circle|ellipse|polygon|polyline|line|text)\b", out):
        raise NotAPicture("nothing is drawn in it")
    return out


DRAW_SVG = (
    "Draw the picture described below as ONE self-contained SVG, 1024x1024 (viewBox=\"0 0 1024 1024\"). Make it look "
    "finished and good: a full background, layered shapes, gradients, soft shadows with filters, a clear subject and "
    "pleasant colours. Use only SVG shapes, text, gradients and filters: no scripts, no images, no links, no fonts from "
    "outside. Reply with only the SVG, nothing before or after it.\n\nThe picture: {prompt}"
)

# ------------------------------------------------------------------------- video

SIZES = {"landscape": (1280, 720), "portrait": (720, 1280), "square": (960, 960)}
FPS = 24
MOTIONS = ("zoom", "slide", "rise", "fade", "pan")
MAX_SCENES, MAX_SECONDS = 8, 60.0


@dataclass
class Scene:
    text: str
    sub: str = ""
    seconds: float = 3.0
    colors: tuple[str, str] = ("#1f2a44", "#0f1424")
    accent: str = "#e9b44c"
    motion: str = "zoom"
    picture: str = ""  # what a picture model should paint behind it, if one can
    background: Image.Image | None = None


@dataclass
class Storyboard:
    title: str
    size: str = "landscape"
    scenes: list[Scene] = field(default_factory=list)
    music: str = "calm"  # a soft track made by code: calm, upbeat, dramatic, or none

    @property
    def seconds(self) -> float:
        return sum(s.seconds for s in self.scenes)


STORYBOARD = (
    "Plan a short video as a storyboard. Reply with JSON only, no other words, in this shape:\n"
    '{{"title": "...", "size": "landscape" | "portrait" | "square", "music": "calm" | "upbeat" | "dramatic" | "none", "scenes": [{{"text": "big words on screen (at most 8 '
    'words)", "sub": "a smaller line, may be empty", "seconds": 2-6, "colors": ["#rrggbb", "#rrggbb"], "accent": '
    '"#rrggbb", "motion": "zoom" | "slide" | "rise" | "fade" | "pan", "picture": "what to show behind the words, as an '
    'image prompt"}}]}}\n'
    "Use 4 to 8 scenes and 12 to 40 seconds in all, unless the request says otherwise. Portrait for shorts, reels or "
    "TikTok. Pick colours that go together and words that tell the story clearly.\n\nThe video: {prompt}"
)

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _color(value: Any, default: str) -> str:
    v = str(value or "").strip()
    return v if _HEX.match(v) else default


def parse_storyboard(text: str, prompt: str) -> Storyboard:
    """The model's plan, checked: bad or missing parts get safe values, and it is never longer than a minute."""
    found = re.search(r"\{[\s\S]*\}", text or "")
    data: dict[str, Any] = {}
    if found:
        try:
            data = json.loads(found.group(0))
        except ValueError:
            data = {}
    size = str(data.get("size", "")).lower()
    if size not in SIZES:
        size = "portrait" if re.search(r"\b(shorts?|reels?|tik ?tok|story|vertical)\b", prompt, re.I) else "landscape"
    scenes: list[Scene] = []
    for raw in (data.get("scenes") or [])[:MAX_SCENES]:
        if not isinstance(raw, dict) or not str(raw.get("text", "")).strip():
            continue
        colors = raw.get("colors") if isinstance(raw.get("colors"), list) else []
        scenes.append(Scene(
            text=" ".join(str(raw["text"]).split())[:80],
            sub=" ".join(str(raw.get("sub", "")).split())[:120],
            seconds=max(1.5, min(8.0, float(raw.get("seconds") or 3) if str(raw.get("seconds", "3")).replace(".", "", 1).isdigit() else 3.0)),
            colors=(_color(colors[0] if colors else "", "#1f2a44"), _color(colors[1] if len(colors) > 1 else "", "#0f1424")),
            accent=_color(raw.get("accent"), "#e9b44c"),
            motion=str(raw.get("motion", "zoom")).lower() if str(raw.get("motion", "zoom")).lower() in MOTIONS else "zoom",
            picture=" ".join(str(raw.get("picture", "")).split())[:300],
        ))
    if not scenes:  # nothing usable came back: a simple title video from the request itself
        words = " ".join(prompt.split())
        scenes = [Scene(text=words[:60] or "Your video", sub="", seconds=4.0), Scene(text="Made with Lumisk", seconds=2.5, motion="fade")]
    total = sum(s.seconds for s in scenes)
    if total > MAX_SECONDS:
        for s in scenes:
            s.seconds = s.seconds * MAX_SECONDS / total
    music = str(data.get("music", "")).lower()
    if music not in MUSIC and music != "none":
        music = "none" if re.search(r"\b(?:no|without) (?:music|sound)\b|\bsilent\b", prompt, re.I) else "calm"
    return Storyboard(title=" ".join(str(data.get("title") or scenes[0].text).split())[:80], size=size, scenes=scenes, music=music)


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in (("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def _gradient(size: tuple[int, int], top: str, bottom: str) -> Image.Image:
    w, h = size
    a, b = _rgb(top), _rgb(bottom)
    column = Image.new("RGB", (1, h))
    column.putdata([tuple(int(a[c] + (b[c] - a[c]) * y / max(1, h - 1)) for c in range(3)) for y in range(h)])
    return column.resize((w, h))


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: Any, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and draw.textlength(lines[-1] + " " + word, font=font) <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines[:4]


def _ease(t: float) -> float:
    return 1 - (1 - max(0.0, min(1.0, t))) ** 3


class Renderer:
    """Draws the frames of a storyboard. Each scene's still parts are drawn once; every frame only moves them."""

    def __init__(self, board: Storyboard) -> None:
        self.board = board
        self.size = SIZES[board.size]
        self.layers = [self._scene_layers(s) for s in board.scenes]

    def _scene_layers(self, scene: Scene) -> tuple[Image.Image, Image.Image]:
        w, h = self.size
        big = (int(w * 1.12), int(h * 1.12))  # room to zoom and pan without showing edges
        if scene.background is not None:
            bg = scene.background.convert("RGB")
            scale = max(big[0] / bg.width, big[1] / bg.height)
            bg = bg.resize((int(bg.width * scale) + 1, int(bg.height * scale) + 1), Image.LANCZOS)
            left, top = (bg.width - big[0]) // 2, (bg.height - big[1]) // 2
            bg = bg.crop((left, top, left + big[0], top + big[1]))
            shade = Image.new("RGB", big, _rgb(scene.colors[1]))
            bg = Image.blend(bg, shade, 0.35)  # the words must stay readable on any picture
        else:
            bg = _gradient(big, *scene.colors)
            glow = Image.new("RGBA", big, (0, 0, 0, 0))
            d = ImageDraw.Draw(glow)
            r = int(min(big) * 0.42)
            d.ellipse((big[0] * 0.62 - r, big[1] * 0.3 - r, big[0] * 0.62 + r, big[1] * 0.3 + r), fill=(*_rgb(scene.accent), 70))
            d.ellipse((big[0] * 0.18 - r * 0.6, big[1] * 0.8 - r * 0.6, big[0] * 0.18 + r * 0.6, big[1] * 0.8 + r * 0.6), fill=(255, 255, 255, 22))
            bg = Image.alpha_composite(bg.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(min(big) // 10))).convert("RGB")
        words = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(words)
        title = _font(int(min(w, h) * (0.085 if len(scene.text) < 30 else 0.065)), bold=True)
        small = _font(int(min(w, h) * 0.038))
        lines = _wrap(d, scene.text, title, int(w * 0.82))
        tall = title.size * 1.18
        sub_lines = _wrap(d, scene.sub, small, int(w * 0.8)) if scene.sub else []
        block = len(lines) * tall + (len(sub_lines) * small.size * 1.35 + small.size if sub_lines else 0)
        y = (h - block) / 2
        for line in lines:
            x = (w - d.textlength(line, font=title)) / 2
            d.text((x + 3, y + 4), line, font=title, fill=(0, 0, 0, 110))
            d.text((x, y), line, font=title, fill=(255, 255, 255, 255))
            y += tall
        if sub_lines:
            bar = int(w * 0.06)
            d.rounded_rectangle(((w - bar) / 2, y + small.size * 0.2, (w + bar) / 2, y + small.size * 0.2 + 6), 3, fill=(*_rgb(scene.accent), 255))
            y += small.size
            for line in sub_lines:
                d.text(((w - d.textlength(line, font=small)) / 2, y), line, font=small, fill=(235, 235, 230, 235))
                y += small.size * 1.35
        return bg, words

    def frame(self, index: int, t: float) -> Image.Image:
        """Scene `index` at `t` (0 to 1 through the scene)."""
        scene = self.board.scenes[index]
        bg, words = self.layers[index]
        w, h = self.size
        zoom = 1.0 + 0.08 * t if scene.motion in ("zoom", "fade", "rise") else 1.04
        cw, ch = int(bg.width / 1.12 / zoom * 1.0), int(bg.height / 1.12 / zoom * 1.0)
        dx = (bg.width - cw) / 2 + (math.sin(t * math.pi / 2) * (bg.width - cw) / 2 * (1 if scene.motion == "pan" else 0))
        dy = (bg.height - ch) / 2
        view = bg.crop((int(dx), int(dy), int(dx) + cw, int(dy) + ch)).resize((w, h), Image.BILINEAR)
        come = _ease(t / 0.22)
        leave = 1 - _ease((t - 0.86) / 0.14) if t > 0.86 else 1.0
        alpha = come * leave
        offset_x = int((1 - come) * w * 0.08) if scene.motion == "slide" else 0
        offset_y = int((1 - come) * h * 0.06) if scene.motion in ("rise", "zoom") else 0
        layer = words if alpha >= 0.999 else _faded(words, alpha)
        view = view.convert("RGBA")
        view.alpha_composite(layer, (offset_x, offset_y))
        if t > 0.9 and index + 1 < len(self.board.scenes):  # a short fade into the next scene
            nxt = self.layers[index + 1][0].resize((w, h), Image.BILINEAR).convert("RGBA")
            view = Image.blend(view, nxt, _ease((t - 0.9) / 0.1) * 0.85)
        done = (sum(s.seconds for s in self.board.scenes[:index]) + t * scene.seconds) / max(0.1, self.board.seconds)
        view = view.convert("RGB")
        bar = ImageDraw.Draw(view, "RGBA")  # a thin line along the bottom shows how far the video has got
        bar.rectangle((0, h - 5, w, h), fill=(255, 255, 255, 40))
        bar.rectangle((0, h - 5, int(w * min(1.0, done)), h), fill=(*_rgb(scene.accent), 230))
        return view

    def frames(self, fps: int = FPS):
        for i, scene in enumerate(self.board.scenes):
            count = max(1, int(round(scene.seconds * fps)))
            for f in range(count):
                yield self.frame(i, f / max(1, count - 1))


def _faded(img: Image.Image, alpha: float) -> Image.Image:
    out = img.copy()
    out.putalpha(img.getchannel("A").point(lambda v: int(v * alpha)))
    return out


# ------------------------------------------------------------------------- music
RATE = 11_025  # the notes are low and soft: this is plenty
# Chords as MIDI notes, how long each lasts, and how many soft beats it has (0: a smooth pad).
MUSIC: dict[str, tuple[list[tuple[int, ...]], float, int]] = {
    "calm": ([(60, 64, 67), (57, 60, 64), (53, 57, 60), (55, 59, 62)], 4.0, 0),
    "upbeat": ([(60, 64, 67), (55, 59, 62), (57, 60, 64), (53, 57, 60)], 2.0, 4),
    "dramatic": ([(57, 60, 64), (53, 57, 60), (48, 52, 55), (52, 55, 59)], 3.0, 0),
}


def music(seconds: float, mood: str = "calm") -> bytes:
    """A quiet background track as a WAV file: soft chords, fading in and out. Made here, note by note."""
    import array
    import wave

    chords, each, beats = MUSIC.get(mood, MUSIC["calm"])
    count = int(max(1.0, seconds) * RATE)
    fade = RATE * 1.2
    step = 2 * math.pi / RATE
    n_each = int(each * RATE)
    sin = math.sin
    loop: list[float] = []
    for chord in chords:  # the chords go round: work out one turn, then repeat it
        f = [440.0 * 2 ** ((note - 69) / 12) * step for note in chord]
        bass = 440.0 * 2 ** ((chord[0] - 81) / 12) * step
        start = len(loop)
        pulse_len = n_each / beats if beats else 0
        loop.extend(
            (sin(f[0] * i) * 0.7 + sin(f[1] * i) * 0.5 + sin(f[2] * i) * 0.5 + 0.15 * sin(2 * f[0] * i) + 0.6 * sin(bass * i))
            * 0.1 * min(1.0, (i - start) / n_each * 8, (1 - (i - start) / n_each) * 6)
            * ((0.55 + 0.45 * (1 - ((i - start) % pulse_len) / pulse_len) ** 2) if beats else 1.0)
            for i in range(start, start + n_each))
        if len(loop) >= count:
            break
    size = len(loop)
    out = array.array("h", (int(max(-1.0, min(1.0, loop[i % size] * min(1.0, i / fade, (count - i) / fade))) * 32767) for i in range(count)))
    if sys.byteorder != "little":
        out.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(out.tobytes())
    return buf.getvalue()


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def render(board: Storyboard, *, ffmpeg: str | None = None) -> tuple[bytes, str]:
    """(file bytes, mime). MP4 with ffmpeg, an animated WebP without it. Runs for a few seconds: call it in a thread."""
    r = Renderer(board)
    w, h = r.size
    ffmpeg = ffmpeg if ffmpeg is not None else ffmpeg_path()
    if ffmpeg:
        with tempfile.TemporaryDirectory() as folder:  # an MP4 that starts playing at once needs a file, not a pipe
            target = os.path.join(folder, "video.mp4")
            sound_in: list[str] = []
            sound_out: list[str] = []
            if board.music in MUSIC:  # our own track, written next to the video; ffmpeg only joins the two
                tune = os.path.join(folder, "music.wav")
                with open(tune, "wb") as f:
                    f.write(music(board.seconds, board.music))
                sound_in, sound_out = ["-i", tune], ["-c:a", "aac", "-b:a", "96k", "-shortest"]
            cmd = [ffmpeg, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS),
                   "-i", "-", *sound_in, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", *sound_out,
                   "-movflags", "+faststart", target]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for frame in r.frames(FPS):
                    proc.stdin.write(frame.tobytes())  # type: ignore[union-attr]
                proc.stdin.close()  # type: ignore[union-attr]
                proc.wait(timeout=300)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                proc.kill()
            if proc.returncode == 0 and os.path.getsize(target) > 1000:
                with open(target, "rb") as f:
                    return f.read(), "video/mp4"
    # No ffmpeg (or it failed): an animated WebP, smaller and at fewer frames a second.
    small = [f.resize((w * 2 // 3, h * 2 // 3), Image.BILINEAR) for f in r.frames(12)]
    buf = io.BytesIO()
    small[0].save(buf, format="WEBP", save_all=True, append_images=small[1:], duration=int(1000 / 12), loop=0, quality=72)
    return buf.getvalue(), "image/webp"
