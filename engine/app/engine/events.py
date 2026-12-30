"""Server-Sent Events plumbing.

The pipeline runs as its own asyncio task and pushes events into an Emitter; the HTTP
response drains the queue. If the browser disconnects, the pipeline keeps going and
saves the answer to the conversation (explicit Stop cancels it instead).

Event contract (the frontend relies on these names and fields):
  meta           task/conversation ids, guest trial info
  routing        stage=classified (intent, difficulty, confidence, signals)
                 stage=ranked (strategy, weights, top candidates with score parts)
  model_selected the model a lane is now using, with the reason
  thinking       short status line for the robot's thought bubble (+ optional reasoning text)
  plan           build plan steps (website builder)
  subtask        a team member started/finished
  token          streamed text for a lane ("main" by default)
  replace        replace a lane's whole text (repair passes)
  fallback       a model failed; switching to the next one (reset=true clears the lane)
  image          a generated image
  done           final stats, credits charged, new balance
  error          friendly error (never raw provider errors or keys)
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'), default=str)}\n\n"


class Emitter:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
        self.started = time.monotonic()
        self.trace: list[dict[str, Any]] = []  # compact timeline kept in the message ("How I decided")
        self.lanes: dict[str, list[str]] = {}
        self.closed = False

    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self.started) * 1000)

    def emit(self, event: str, **data: Any) -> None:
        if not self.closed:
            self.queue.put_nowait((event, data))

    # -- text lanes --------------------------------------------------------------
    def token(self, text: str, lane: str = "main") -> None:
        if not text:
            return
        self.lanes.setdefault(lane, []).append(text)
        self.emit("token", text=text, lane=lane)

    def reset_lane(self, lane: str = "main") -> None:
        self.lanes[lane] = []

    def replace(self, text: str, lane: str = "main") -> None:
        self.lanes[lane] = [text]
        self.emit("replace", text=text, lane=lane)

    def lane_text(self, lane: str = "main") -> str:
        return "".join(self.lanes.get(lane, []))

    # -- status ------------------------------------------------------------------
    def step(self, stage: str, text: str, **extra: Any) -> None:
        """A status line for the thought bubble; also recorded in the decision timeline."""
        ms = self.elapsed_ms()
        self.trace.append({"ms": ms, "stage": stage, "text": text})
        self.emit("thinking", stage=stage, text=text, ms=ms, **extra)

    def note(self, text: str) -> None:
        """Timeline-only entry (no event)."""
        self.trace.append({"ms": self.elapsed_ms(), "stage": "note", "text": text})

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.queue.put_nowait(None)
