"""Model router.

    score = quality_fit * w_quality + reliability * w_reliability + speed * w_speed + cost_efficiency * w_cost

* quality_fit depends on difficulty: for easy requests every decent model is "good
  enough" (so speed and cost decide), for hard ones the curve strongly favours the best.
* reliability comes from live health (success EWMA per provider and model, half-open
  circuits count half).
* speed blends measured tokens/second and time-to-first-token (long outputs weight tps).
* cost_efficiency is log-scaled blended price (local and very cheap models score 1.0).
Weights are editable in the admin dashboard. Plans gate model tiers (free users only
get the efficient tier). Each team role (planner, coder, reviewer...) shifts the
difficulty and weights, so helpers are fast and cheap while the coder is the strongest.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..providers.base import ModelSpec
from ..providers.health import health
from ..providers.registry import SHORT_REST_S, registry
from ..spend import guard as spend_guard
from .classifier import INTENT_LABEL

DIFFICULTIES = ("easy", "medium", "hard")

# role -> (difficulty shift, weight override or None = the admin weights)
ROLE_PROFILES: dict[str, tuple[int, dict[str, float] | None]] = {
    "main": (0, None),
    "compare": (0, None),
    "drafter": (0, None),
    "coder": (1, {"quality": 0.62, "reliability": 0.2, "speed": 0.1, "cost": 0.08}),
    "editor": (1, {"quality": 0.55, "reliability": 0.2, "speed": 0.15, "cost": 0.1}),
    "synthesizer": (1, {"quality": 0.6, "reliability": 0.2, "speed": 0.1, "cost": 0.1}),
    "planner": (-1, {"quality": 0.4, "reliability": 0.2, "speed": 0.25, "cost": 0.15}),
    "copywriter": (0, {"quality": 0.45, "reliability": 0.2, "speed": 0.2, "cost": 0.15}),
    "designer": (0, {"quality": 0.45, "reliability": 0.2, "speed": 0.2, "cost": 0.15}),
    "reviewer": (-1, {"quality": 0.35, "reliability": 0.2, "speed": 0.3, "cost": 0.15}),
    "verifier": (-1, {"quality": 0.35, "reliability": 0.2, "speed": 0.3, "cost": 0.15}),
    "repair": (0, {"quality": 0.5, "reliability": 0.2, "speed": 0.2, "cost": 0.1}),
    "enhancer": (-2, {"quality": 0.3, "reliability": 0.2, "speed": 0.3, "cost": 0.2}),
    "vision": (0, {"quality": 0.5, "reliability": 0.2, "speed": 0.2, "cost": 0.1}),
    # Pressing buttons for someone who is waiting: many small steps, so the first word matters more than brilliance.
    "operator": (0, {"quality": 0.38, "reliability": 0.27, "speed": 0.3, "cost": 0.05}),
    "image": (0, {"quality": 0.55, "reliability": 0.25, "speed": 0.1, "cost": 0.1}),
}
# The app hears "hey Lumisk" with this model when the other transcribers are used up. Answers leave its free limit
# alone as long as anyone else decent is there: slow answers are a nuisance, a deaf assistant is broken.
KEPT_FOR_HEARING = {"google/gemini-flash-lite-latest"}
# Real work goes to the very best models (Claude Fable and Opus, GPT-6...) whenever the plan includes them and the account can
# pay for them. Without this, a good free model nearly always wins on price.
BEST_Q, BEST_BONUS = 0.94, 0.15
BEST_FOR = {"main", "coder", "builder", "editor", "synthesizer", "polisher"}
_LONG_OUTPUT = {"website_build", "code", "document", "data_analysis"}


def _clip(value: float) -> float:
    return max(0.0, min(1.0, value))


def quality_fit(q: float, difficulty: str) -> float:
    if difficulty == "easy":
        return min(1.0, q / 0.72) ** 2
    if difficulty == "hard":
        return _clip((q - 0.65) / 0.33) ** 1.5
    return _clip((q - 0.5) / 0.45)


def speed_score(tps: float, ttft_ms: float, task: str) -> float:
    tps_s = _clip(math.log(max(tps, 1.0) / 8) / math.log(500 / 8))
    ttft_s = _clip(1 - math.log(max(ttft_ms, 100.0) / 250) / math.log(10_000 / 250))
    return 0.7 * tps_s + 0.3 * ttft_s if task in _LONG_OUTPUT else 0.4 * tps_s + 0.6 * ttft_s


def cost_score(model: ModelSpec) -> float:
    if "image_gen" in model.capabilities:
        if model.image_price <= 0:
            return 1.0
        return _clip(1 - math.log10(model.image_price / 0.005) / math.log10(0.25 / 0.005))
    blended = (model.price_in * 3 + model.price_out) / 4  # typical request: ~3 input tokens per output token
    if blended <= 0:
        return 1.0
    return _clip(1 - math.log10(blended / 0.05) / math.log10(30 / 0.05))


def shift_difficulty(difficulty: str, shift: int) -> str:
    index = DIFFICULTIES.index(difficulty) if difficulty in DIFFICULTIES else 1
    return DIFFICULTIES[max(0, min(2, index + shift))]


@dataclass
class Candidate:
    model: ModelSpec
    score: float
    parts: dict[str, float]
    weights: dict[str, float]
    task: str
    difficulty: str
    reason: str = ""
    extras: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        m = self.model
        return {
            "id": m.id,
            "name": m.display_name,
            "provider": registry.provider_name(m.provider_id),
            "provider_id": m.provider_id,
            "score": round(self.score, 3),
            "parts": {k: round(v, 3) for k, v in self.parts.items()},
            "tier": m.tier,
            "is_mock": m.is_mock,
            "is_local": m.is_local,
        }


class NoModelAvailable(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def required_caps(task: str) -> set[str]:
    if task == "image":
        return {"image_gen"}
    if task in ("video", "audio"):
        return {f"{task}_gen"}
    return {"text"}


def rank(
    task: str,
    difficulty: str,
    tiers: Iterable[str],
    weights: dict[str, float],
    *,
    role: str = "main",
    models: list[ModelSpec] | None = None,
    exclude: set[str] | None = None,
    pinned: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 1_000,
    require: Iterable[str] = (),
    resting: bool = False,
) -> list[Candidate]:
    """Score every usable model for this task. Returns best first (pinned model first if usable).

    `resting` adds, at the very end, models that are only taking a short break (busy, or over a limit per
    minute). The executor waits for one of those when nobody else is left.

    `require` adds capabilities the request needs on top of the task's own, e.g. "vision" when
    images are attached.
    """
    shift, override = ROLE_PROFILES.get(role, (0, None))
    role_difficulty = shift_difficulty(difficulty, shift)
    w = override or weights
    allowed_tiers = set(tiers)
    need = required_caps(task) | set(require)
    pool = models if models is not None else registry.available_models(resting)
    exclude = exclude or set()
    # Simulators only fill in while no real cloud model can do the job.
    has_cloud = any(not m.is_mock and not m.is_local and need <= set(m.capabilities) for m in pool)

    out: list[Candidate] = []
    later: list[Candidate] = []
    for model in pool:
        if model.id in exclude or not need <= set(model.capabilities):
            continue
        if model.tier not in allowed_tiers or not spend_guard.allows(model):
            continue
        rests = resting and not model.is_local and registry.wait_left(model) > 0
        if rests:
            if registry.wait_left(model) > SHORT_REST_S:
                continue
        elif not health.allow(model):
            continue
        if "text" in need and input_tokens + min(output_tokens, model.max_output) > model.context_window:
            continue
        if not registry.affordable(model, output_tokens):
            continue
        parts = _parts(model, task, role_difficulty)
        score = sum(parts[k] * w.get(k, 0.0) for k in parts)
        extras: list[str] = []
        if task == "research" and "search" in model.capabilities:
            score += 0.08  # can cite live web sources
            extras.append("live web search")
        if role in BEST_FOR and difficulty != "easy" and model.q(task) >= BEST_Q and not (model.is_mock or model.is_local):
            score += BEST_BONUS
            extras.append("one of the best models there is")
        if model.id in KEPT_FOR_HEARING:
            score -= 0.35
        if model.is_mock and has_cloud:
            score -= 0.5  # never prefer a simulator over a real cloud model
        (later if rests else out).append(Candidate(model, score, parts, w, task, role_difficulty, extras=extras))

    out.sort(key=lambda c: c.score, reverse=True)
    later.sort(key=lambda c: c.score, reverse=True)
    out += later
    if pinned:
        for index, cand in enumerate(out):
            if cand.model.id == pinned:
                out.insert(0, out.pop(index))
                cand.extras.append(PICKED)
                break
    for cand in out[:6]:
        cand.reason = explain(cand, out)
    return out


def _parts(model: ModelSpec, task: str, difficulty: str) -> dict[str, float]:
    return {
        "quality": quality_fit(model.q(task), difficulty),
        "reliability": health.reliability(model),
        "speed": speed_score(health.tps(model), health.ttft(model), task) * _thinking_delay(model, task, difficulty),
        "cost": cost_score(model),
    }


def _thinking_delay(model: ModelSpec, task: str, difficulty: str) -> float:
    """A model that always thinks first spends seconds on "hi" or "thanks": for easy chat, answering at once wins."""
    if difficulty == "easy" and task not in _LONG_OUTPUT and "reasoning" in model.capabilities:
        return 0.55
    return 1.0


PICKED = "you picked this model"


def pinned_candidate(model: ModelSpec, task: str, difficulty: str, weights: dict[str, float],
                     role: str = "main") -> Candidate:
    """The model the user picked, as the only candidate (no ranking against other models)."""
    shift, override = ROLE_PROFILES.get(role, (0, None))
    role_difficulty = shift_difficulty(difficulty, shift)
    w = override or weights
    parts = _parts(model, task, role_difficulty)
    return Candidate(model, sum(parts[k] * w.get(k, 0.0) for k in parts), parts, w, task, role_difficulty,
                     reason=PICKED, extras=[PICKED])


def pinned_problem(model_id: str | None, require: Iterable[str] = (), input_tokens: int = 0,
                   output_tokens: int = 1_000) -> NoModelAvailable | None:
    """Why the model the user picked can't take this request (None when it can). Nothing else
    steps in for a picked model, so the message names the model and the real reason."""
    model = registry.models.get(model_id or "")
    if model is None:
        return NoModelAvailable("model_unavailable", "The model you picked isn't connected any more. "
                                                     "Pick another model, or choose Auto.")
    name, provider = model.display_name, registry.provider_name(model.provider_id)
    if model.id in registry.disabled_models:
        return NoModelAvailable("model_unavailable", f"{name} is switched off right now. Pick another model, or choose Auto.")
    if model.id in registry.unavailable:
        return NoModelAvailable("model_unavailable", f"{name} isn't available from {provider} any more (it was retired, "
                                                     "or this account can't use it). Pick another model, or choose Auto.")
    problem = registry.provider_problem(model.provider_id, free=model.is_free)
    if problem:
        return NoModelAvailable("model_unavailable", f"{name} can't answer right now because {provider} {problem}. "
                                                     "Pick another model, or choose Auto.")
    missing = set(require) - set(model.capabilities)
    if "vision" in missing:
        return NoModelAvailable("model_cant_see", f"{name} can't read images. Pick a model with the eye icon, "
                                                  "or choose Auto.")
    if missing:
        return NoModelAvailable("model_unavailable", f"{name} can't do this kind of request. Pick another model, "
                                                     "or choose Auto.")
    if "text" in model.capabilities and input_tokens + min(output_tokens, model.max_output) > model.context_window:
        return NoModelAvailable("too_long", f"This conversation and its files are too long for {name}. Start a new "
                                            "chat, or pick a model that can read more.")
    if not spend_guard.allows(model):
        return NoModelAvailable("spend_cap", "We've reached our usage limit for now, so new requests are paused. "
                                             "Please try again later.")
    return None


def no_model_error(task: str, tiers: Iterable[str], require: Iterable[str] = (), input_tokens: int = 0) -> NoModelAvailable:
    """Explain why nothing could be routed (upgrade vs. nothing connected vs. too long)."""
    need = required_caps(task) | set(require)
    usable = [m for m in registry.available_models() if need <= set(m.capabilities)]
    if "vision" in need and not usable:
        return NoModelAvailable("no_vision_model", "None of the connected models can read images yet. "
                                                   "Connect a vision model (Anthropic, OpenAI or Gemini) or send text instead.")
    allowed = [m for m in usable if m.tier in set(tiers)]
    if input_tokens and "text" in need and allowed and all(m.context_window < input_tokens + 1_000 for m in allowed):
        return NoModelAvailable("too_long", "This conversation and its files are too long for the connected models. "
                                            "Start a new chat, or attach less.")
    if spend_guard.blocked and not any(spend_guard.allows(m) for m in usable):
        return NoModelAvailable("spend_cap", "We've reached our usage limit for now, so new requests are paused. "
                                             "Please try again later.")
    if usable and not any(m.tier in set(tiers) for m in usable):
        return NoModelAvailable("upgrade_required", "The models connected for this task need a paid plan. Upgrade to use them.")
    if task in ("video", "audio"):
        return NoModelAvailable("unsupported", f"{task.title()} generation isn't connected yet. It's on the roadmap.")
    if task == "image":
        return NoModelAvailable("no_model", "No image model is connected yet. Add an OpenAI key to enable image generation.")
    return NoModelAvailable("no_model", "None of the connected models can take this request right now. "
                                        "You weren't charged; please try again in a moment.")


def pick_team(ranked: list[Candidate], size: int, min_ratio: float = 0.72) -> list[Candidate]:
    """Pick `size` strong candidates, preferring different providers (diverse drafts)."""
    ranked = [c for c in ranked if health.allow(c.model)] or ranked  # nobody waits for a draft
    if not ranked:
        return []
    top = ranked[0].score
    chosen: list[Candidate] = [ranked[0]]
    providers = {ranked[0].model.provider_id}
    remaining = [c for c in ranked[1:] if c.score >= top * min_ratio]
    while remaining and len(chosen) < size:
        best = max(remaining, key=lambda c: c.score - (0.04 if c.model.provider_id in providers else 0.0))
        chosen.append(best)
        providers.add(best.model.provider_id)
        remaining.remove(best)
    return chosen


def explain(cand: Candidate, ranked: list[Candidate]) -> str:
    """Short human reason, used in the 'why?' tooltip."""
    m = cand.model
    label = INTENT_LABEL.get(cand.task, cand.task)
    if PICKED in cand.extras:
        return PICKED
    others = [c for c in ranked if c is not cand]
    if not others:
        return f"the only model available for {label}"
    rival = others[0]
    deltas = {k: (cand.parts[k] - rival.parts[k]) * cand.weights.get(k, 0.0) for k in cand.parts}
    edge = max(deltas, key=lambda k: deltas[k])
    tps = round(health.tps(m))
    article = "an" if cand.difficulty[:1] in "aeiou" else "a"  # "an easy request", "a hard request"
    if cand.extras and "live web search" in cand.extras:
        return f"best for {label}: answers with live web sources"
    if edge == "quality" or deltas[edge] <= 0:
        return f"best for {label}: top quality for {article} {cand.difficulty} request"
    if edge == "speed":
        return f"best for {label}: fastest strong option (~{tps} tok/s)"
    if edge == "cost":
        return f"best for {label}: quality is enough for {article} {cand.difficulty} request at a fraction of the cost"
    return f"best for {label}: most reliable option right now"
