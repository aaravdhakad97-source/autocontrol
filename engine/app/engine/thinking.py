"""Thinking: how every model gets to think before it answers, and how that thinking reaches the user.

* Models with built-in reasoning (GPT-5, o-series, Claude, Gemini 2.5, DeepSeek R1, Qwen3...) think natively;
  the adapters set how hard they think from the request's difficulty.
* Models without it are asked to think first, inside <thinking>...</thinking>, on requests where planning
  pays off (hard ones, and medium code, debugging, analysis and research). Many open models also write
  <think>...</think> on their own.
* ThinkSplitter takes that block out of the answer as it streams, so the user sees it as the collapsible
  "Thinking" section, never as part of the answer. Only a block at the very start counts: code in an
  answer that happens to contain "<think>" is left alone.
"""
from __future__ import annotations

import re

from ..providers.base import ModelSpec

_OPEN = re.compile(r"^\s*<(think|thinking|reasoning)>", re.I)
_PREFIXES = ("<think>", "<thinking>", "<reasoning>")
_PLANNING_INTENTS = {"code", "debug", "data_analysis", "research", "document"}
THINK_ROLES = ("main", "builder", "synthesizer", "agent")

THINK_FIRST = (
    "Think before you answer. Start your reply with <thinking> and, inside it, work privately: what does the user "
    "actually want and what would a great answer deliver; the constraints, edge cases and traps; your plan for the "
    "answer; then check the plan for mistakes. Be brief and concrete (under 250 words). Close with </thinking>, then "
    "write the answer for the user. Never mention the thinking in the answer."
)


def wants_think_first(model: ModelSpec, role: str, intent: str, difficulty: str) -> bool:
    """Ask this model to think in tags first? Not for native reasoners, simulators, models on this computer
    (slow), or quick questions."""
    if model.is_mock or model.is_local or "reasoning" in model.capabilities:
        return False
    if not role.startswith(THINK_ROLES) or intent in ("image", "video", "audio", "translation", "website_build"):
        return False
    return difficulty == "hard" or (difficulty == "medium" and intent in _PLANNING_INTENTS)


class ThinkSplitter:
    """Feed streamed text; get back (thinking, answer) pieces. Handles tags split across chunks."""

    def __init__(self) -> None:
        self.state = "start"  # start -> think -> text   (or start -> text)
        self.buffer = ""
        self.close = ""
        self.unclosed_thinking = ""

    def feed(self, text: str) -> tuple[str, str]:
        if self.state == "text":
            return "", text
        self.buffer += text
        if self.state == "start":
            stripped = self.buffer.lstrip()
            if not stripped:
                return "", ""
            match = _OPEN.match(self.buffer)
            if match:
                self.state = "think"
                self.close = f"</{match.group(1).lower()}>"
                self.buffer = self.buffer[match.end():]
            elif any(p.startswith(stripped.lower()) for p in _PREFIXES):
                return "", ""  # could still become an opening tag
            else:
                self.state = "text"
                out, self.buffer = self.buffer, ""
                return "", out
        # state == "think"
        lowered = self.buffer.lower()
        end = lowered.find(self.close)
        if end >= 0:
            thought = self.buffer[:end]
            rest = self.buffer[end + len(self.close):].lstrip()
            self.buffer = ""
            self.state = "text"
            self.unclosed_thinking = ""
            return thought, rest
        keep = len(self.close) - 1  # the closing tag may be arriving in pieces
        thought, self.buffer = self.buffer[:-keep] if len(self.buffer) > keep else "", self.buffer[-keep:]
        self.unclosed_thinking += thought
        return thought, ""

    def flush(self) -> tuple[str, str]:
        """End of stream. An opening tag that never closed means the model wrote its answer inside it:
        that text becomes the answer rather than vanishing."""
        if self.state == "think":
            leftover = self.buffer
            answer = (self.unclosed_thinking + leftover).strip()
            self.buffer, self.state = "", "text"
            return leftover, answer
        out, self.buffer = self.buffer, ""
        return "", out


def effort_for(difficulty: str) -> str:
    return {"easy": "low", "medium": "medium", "hard": "high"}.get(difficulty, "medium")
