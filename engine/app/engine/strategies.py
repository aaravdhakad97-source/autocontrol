"""Orchestration strategies: how one request is spread over one or many models.

single        the best model answers, with failover down the ranking (a local model last)
fusion        "Team mode": 2-3 diverse models draft in parallel, the strongest merges them
pipeline      website build team: planner -> copywriter || designer -> coder -> reviewer (+ repair)
website_edit  an editor model applies a follow-up change to the last generated site
compare       2-3 models answer side by side, each in its own lane
image         image generation with failover

Models working together is what Auto does. When the user picks a model, that model works
alone: it answers, builds and repairs by itself, nothing fails over to another model, and
the cross-model checks (verifier, reviewer, team) are skipped.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

from .. import filestore
from ..config import settings
from ..providers.base import GenerateRequest, ModelSpec, ProviderError
from ..providers.health import health
from ..providers.registry import registry
from . import codecheck, design, media_make, prompts, router, site
from .classifier import NEEDS_WORKING, wants_app
from .context import ChatContext
from .events import Emitter
from .executor import AllModelsFailed, ExecResult, Executor, model_public

STRATEGY_LABEL: dict[str, str] = {
    "single": "Single best model",
    "fusion": "Team mode: parallel drafts merged by the strongest model",
    "pipeline": "Build team: planner → copywriter + designer → coder → reviewer",
    "website_edit": "Site editor",
    "compare": "Side-by-side comparison",
    "image": "Image generation",
    "video": "Video: a storyboard, pictures for its scenes, then Lumisk's own renderer",
    "agent": "Agent: works step by step in a private sandbox",
    "research": "Research: searches, reads the best pages, then writes it up",
}
VERIFY_INTENTS = {"code", "debug", "research", "data_analysis"}


@dataclass
class StrategyResult:
    content: str
    model: ModelSpec | None
    reason: str = ""
    artifact: dict[str, Any] | None = None
    lanes: list[dict[str, Any]] | None = None
    images: list[dict[str, Any]] | None = None
    team: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    thinking: str = ""
    thinking_ms: int | None = None  # how long the model thought before its first word
    verification: dict[str, Any] | None = None
    code_check: dict[str, Any] | None = None  # {"checked", "broken", "fixed", "model"?}
    agent: dict[str, Any] | None = None  # Agent mode: {"steps", "files", "previews", "sandbox"}

    @property
    def refusal(self) -> bool:
        return self.finish_reason == "refusal"


# --------------------------------------------------------------------- helpers
def _meta(ctx: ChatContext, strategy: str, **extra: Any) -> dict[str, Any]:
    """Hints for the simulators (real providers ignore metadata)."""
    return {"prompt": ctx.request_text(), "intent": ctx.intent, "difficulty": ctx.difficulty,
            "strategy_label": STRATEGY_LABEL.get(strategy, strategy),
            "images": [{"name": i.get("name"), "width": i.get("width"), "height": i.get("height")} for i in ctx.images],
            "files": [a.get("name") for a in ctx.attachments], "tools": list(dict.fromkeys(ctx.tools_used)),
            "sources": ctx.sources[:6], **extra}


def _rank(ctx: ChatContext, *, task: str | None = None, role: str = "main", exclude: set[str] | None = None,
          pinned: str | None = None, output_tokens: int = 2_000, required: bool = True) -> list[router.Candidate]:
    task = task or ctx.intent
    need = ctx.needs() if task not in ("image", "video", "audio") else ()
    ranked = router.rank(task, ctx.difficulty, ctx.tiers, ctx.weights, role=role, exclude=exclude, pinned=pinned,
                         input_tokens=ctx.input_tokens(), output_tokens=output_tokens, require=need, resting=required)
    if not ranked and required:
        raise router.no_model_error(task, ctx.tiers, need, ctx.input_tokens())
    return ranked


def _solo(ctx: ChatContext, *, task: str | None = None, role: str = "main",
          output_tokens: int = 2_000) -> list[router.Candidate]:
    """The model the user picked, alone. Raises a clear, model-specific error when it can't take this."""
    task = task or ctx.intent
    need = router.required_caps(task) | (set(ctx.needs()) if task not in ("image", "video", "audio") else set())
    problem = router.pinned_problem(ctx.pinned_model, need, ctx.input_tokens(), output_tokens)
    if problem is not None:
        raise problem
    model = registry.models[ctx.pinned_model or ""]
    return [router.pinned_candidate(model, task, ctx.difficulty, ctx.weights, role=role)]


AUTO_ATTEMPTS = 6


def _cloud_first(ranked: list[router.Candidate], *, drop_local: bool = False) -> list[router.Candidate]:
    """Cloud models in rank order, then models on this computer (or none of them, with drop_local, as
    long as a cloud model is there). Local models are slow on most computers, and loading one can make
    the whole machine lag."""
    cloud = [c for c in ranked if not c.model.is_local]
    if drop_local:
        return cloud or ranked
    return [*cloud, *(c for c in ranked if c.model.is_local)]


def _pool(ranked: list[router.Candidate]) -> list[router.Candidate]:
    """Failover order for Auto: every cloud model first, a model on this computer last. Run it with
    local_last_resort=True: the local model still gets its try after the attempt budget is spent, so
    running out of cloud models still ends in an answer when the computer can take it."""
    return _cloud_first(ranked)


def _announce(ctx: ChatContext, em: Emitter, ranked: list[router.Candidate], strategy: str) -> None:
    ctx.candidates = [c.public() | {"reason": c.reason} for c in ranked[:5]]
    ctx.routing_ms = em.elapsed_ms()
    em.emit("routing", stage="ranked", strategy=strategy, strategy_label=STRATEGY_LABEL.get(strategy, strategy),
            weights=ranked[0].weights if ranked else ctx.weights, candidates=ctx.candidates, routing_ms=ctx.routing_ms)


SITE_TOKENS = 20_000  # a full page plus the thinking some models count as output


def _max_out(ctx: ChatContext) -> int:
    return ctx.plan.max_output_tokens


def parse_verdict(text: str) -> dict[str, Any] | None:
    match = re.search(r"\{[\s\S]*\}", text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict) or "ok" not in data:
        return None
    issues = [str(i)[:200] for i in (data.get("issues") or []) if str(i).strip()][:5]
    return {"ok": bool(data.get("ok")), "issues": issues}


# A helper makes the page better, but nobody should wait minutes for one: past this the build goes on without it.
HELPER_LIMIT_S = {"plan": 25.0, "copy": 30.0, "design": 30.0, "review": 60.0, "repair": 170.0}


async def _helper(ex: Executor, em: Emitter, step_id: str, role: str, req: GenerateRequest,
                  ranked: list[router.Candidate], ctx: ChatContext) -> ExecResult | None:
    """Run a non-streamed team member; a failure is reported but doesn't sink the job. Team members run
    side by side, so none of them loads a model on this computer while cloud models are there."""
    ranked = _cloud_first(ranked, drop_local=True)
    em.emit("subtask", id=step_id, role=role, status="running", model=model_public(ranked[0].model))
    started = time.monotonic()
    try:
        async with asyncio.timeout(HELPER_LIMIT_S.get(step_id, 60.0)):
            res = await ex.run(req, ranked[:12], lane=step_id, stream=False, announce=False, max_attempts=3)
    except (AllModelsFailed, TimeoutError) as exc:
        waiting = next((c.model for c in ranked if health.allow(c.model)), None)
        if isinstance(exc, TimeoutError) and waiting is not None:
            health.record_stall(waiting)  # others go first next time
        em.emit("subtask", id=step_id, role=role, status="failed")
        ctx.notes.append(f"The {role} step was skipped (no model available).")
        return None
    em.emit("subtask", id=step_id, role=role, status="done", model=model_public(res.model),
            ms=int((time.monotonic() - started) * 1000))
    return res


# ---------------------------------------------------------------------- single
async def run_single(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    solo = bool(ctx.pinned_model)
    ranked = _solo(ctx, output_tokens=_max_out(ctx)) if solo else _rank(ctx, output_tokens=_max_out(ctx))
    _announce(ctx, em, ranked, "single")
    top = ranked[0]
    if solo:
        em.step("routing", f"Using {top.model.display_name}, the model you picked.")
    else:
        em.step("routing", f"Picked {top.model.display_name}: {top.reason}.")
    req = GenerateRequest(
        messages=ctx.messages(), system=prompts.system_prompt(ctx.intent), max_tokens=_max_out(ctx),
        difficulty=ctx.difficulty, intent=ctx.intent, role="main", metadata=_meta(ctx, "single"),
    )
    em.step("generating", f"{top.model.display_name} is on it…")
    if solo:
        res = await ex.run(req, ranked, exclusive=True)
    else:
        res = await ex.run(req, _pool(ranked), max_attempts=AUTO_ATTEMPTS, local_last_resort=True)
    return StrategyResult(res.text, res.model, top.reason if res.model.id == top.model.id else "backup model after a failover",
                          finish_reason=res.finish_reason, thinking=res.thinking,
                          thinking_ms=res.ttft_ms if res.thinking else None)


# ---------------------------------------------------------------------- fusion
async def run_fusion(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    if ctx.pinned_model:  # a picked model works alone (the chat route already turns Team off for it)
        ctx.strategy = "single"
        return await run_single(ctx, em, ex)
    ranked = _rank(ctx, role="drafter", output_tokens=3_000)
    # Drafts run side by side: a local model among them would load while the others work.
    team = router.pick_team(_cloud_first(ranked, drop_local=True), 3 if ctx.difficulty == "hard" else 2)
    if len(team) < 2:
        if not ctx.auto_team:  # the user asked for a team; say why they got one model
            ctx.notes.append("Only one model was available, so Team mode answered with a single model.")
        ctx.strategy = "single"
        return await run_single(ctx, em, ex)
    if ctx.auto_team:
        ctx.notes.append("This looked hard, so several models worked on it together (Team mode). "
                         "You can switch this off in Settings → Preferences.")
    _announce(ctx, em, ranked, "fusion")
    synth_ranked = _rank(ctx, role="synthesizer", output_tokens=_max_out(ctx))
    team_ids = {c.model.id for c in team}
    em.emit("plan", steps=[
        *({"id": f"draft-{i}", "role": "drafter", "title": f"Draft {i + 1}", "model": model_public(c.model)} for i, c in enumerate(team)),
        {"id": "synth", "role": "synthesizer", "title": "Merge the best answer", "model": model_public(synth_ranked[0].model)},
    ])
    em.step("drafting", f"{len(team)} models are drafting in parallel: " + ", ".join(c.model.display_name for c in team) + "…")

    draft_tokens = min(3_000, _max_out(ctx))

    async def draft(index: int, cand: router.Candidate) -> ExecResult | None:
        pool = [cand] + [c for c in ranked if c.model.id not in team_ids]
        req = GenerateRequest(
            messages=ctx.messages(), system=prompts.system_prompt(ctx.intent, role="drafter"), max_tokens=draft_tokens,
            difficulty=ctx.difficulty, intent=ctx.intent, role=f"draft{index}", metadata=_meta(ctx, "fusion"),
        )
        return await _helper(ex, em, f"draft-{index}", "drafter", req, pool, ctx)

    results = await asyncio.gather(*(draft(i, c) for i, c in enumerate(team)))
    drafts = [(r.model.display_name, r.text) for r in results if r is not None]
    if not drafts:  # the whole team failed: one model still answers, down the usual failover order
        ctx.notes.append("The team drafts didn't come through, so a single model answered.")
        ctx.strategy = "single"
        return await run_single(ctx, em, ex)

    lead = synth_ranked[0].model.display_name
    em.emit("subtask", id="synth", role="synthesizer", status="running", model=model_public(synth_ranked[0].model))
    em.step("synthesizing", f"{lead} is merging {len(drafts)} drafts into one answer…")
    req = GenerateRequest(
        messages=ctx.messages(prompts.synth_brief(ctx.user_content(), drafts)),
        system=prompts.system_prompt(ctx.intent, role="synthesizer"), max_tokens=_max_out(ctx),
        difficulty=ctx.difficulty, intent=ctx.intent, role="synthesizer",
        metadata=_meta(ctx, "fusion", drafters=[name for name, _ in drafts]),
    )
    started = time.monotonic()
    res = await ex.run(req, _pool(synth_ranked), max_attempts=AUTO_ATTEMPTS, local_last_resort=True)
    em.emit("subtask", id="synth", role="synthesizer", status="done", model=model_public(res.model),
            ms=int((time.monotonic() - started) * 1000))
    team_info = [{"role": "drafter", "model": r.model.display_name, "ms": r.latency_ms} for r in results if r]
    team_info.append({"role": "synthesizer", "model": res.model.display_name, "ms": res.latency_ms})
    return StrategyResult(res.text, res.model, f"merged drafts from {len(drafts)} models", team=team_info,
                          finish_reason=res.finish_reason, thinking=res.thinking)


# --------------------------------------------------------------- website build
def _site_content(summary: str, html: str) -> str:
    summary = summary.strip() or "Here's your website."
    return f"{summary}\n\n```html\n{html}\n```"


def _summary_of(text: str) -> str:
    cut = text.find("```")
    return (text[:cut] if cut >= 0 else "").strip()


async def _craft(ctx: ChatContext, em: Emitter) -> str:
    """Art direction, quality bar and real photos for this site."""
    photos = await design.find_photos(registry.http, ctx.request_text(), suggested=ctx.photo_queries)
    ctx.photos = photos
    chosen = design.pick(ctx.request_text())
    em.step("designing", f"Art direction: {chosen.name}" + (f", with {len(photos)} matching photos" if photos else "") + ".")
    if photos:
        ctx.tools_used.append("photos")
    return design.context_for(ctx.request_text(), photos)


_CONTINUE = ("Your reply stopped before the end of the file. Continue exactly from the last character: no repetition, no "
             "explanation, no code fence. Write the sections that are still missing, the footer and the script, close every "
             "open tag and end with </html>.")


async def _finish_page(ctx: ChatContext, em: Emitter, ex: Executor, req: GenerateRequest, res: ExecResult,
                       candidates: list[router.Candidate], *, solo: bool) -> ExecResult:
    """A page that hit the output limit is continued where it stopped, instead of being delivered half done."""
    for _ in range(2):
        if "</html>" in res.text.lower() or not site.extract_html(res.text) or ctx.remaining() < 60 or ctx.stopped:
            break
        res = replace(res, text=re.sub(r"\n?```\s*$", "", res.text))  # a fence closed too early
        em.step("coding", f"The page is long, so {res.model.display_name} is writing the rest…")
        pool = sorted(candidates, key=lambda c: c.model.id != res.model.id)
        more_req = replace(req, messages=[*req.messages, {"role": "assistant", "content": res.text},
                                          {"role": "user", "content": _CONTINUE}])
        try:
            more = await ex.run(more_req, pool, lane="finish", stream=False, announce=False, exclusive=solo, max_attempts=3)
        except AllModelsFailed:
            break
        rest = re.sub(r"^\s*```(?:html)?[^\n]*\n|\n?```\s*$", "", more.text)
        if rest.lstrip().lower().startswith("<!doctype"):  # it started over: use that version if it's complete
            if "</html>" not in rest.lower():
                break
            return replace(res, text=f"{_summary_of(res.text)}\n\n```html\n{rest}\n```", finish_reason="stop")
        for size in range(min(200, len(rest)), 7, -1):  # drop the few characters it repeated
            if res.text.endswith(rest[:size]):
                rest = rest[size:]
                break
        res = replace(res, text=res.text + rest, finish_reason=more.finish_reason)
    return res


def _real_images(ctx: ChatContext, html: str, fixes: list[str]) -> str:
    html, swapped = design.fix_images(html, ctx.photos, ctx.request_text())
    if swapped:
        fixes.append(f"replaced {swapped} made-up image link{'s' if swapped > 1 else ''}")
    return design.fix_layout(html)


async def _polish(ctx: ChatContext, em: Emitter, ex: Executor, html: str, craft: str,
                  candidates: list[router.Candidate], *, solo: bool, team: list[dict[str, Any]]) -> str:
    """One design pass on a page that came out flat (few sections, no motion, no visuals...)."""
    if wants_app(ctx.request_text()):
        return html  # the richness score measures marketing pages; an app is judged by whether it works
    score, missing = design.richness(html, ctx.photos)
    photos_unused = bool(ctx.photos) and not any(p["url"] in html or p["url"].replace("&", "&amp;") in html for p in ctx.photos)
    if (score >= 8 and not photos_unused) or not missing or ctx.remaining() < 75 or ctx.stopped:
        return html
    em.emit("subtask", id="polish", role="editor", status="running", model=model_public(candidates[0].model))
    em.step("polishing", f"The page looks plain ({score}/10), so {candidates[0].model.display_name} is giving it a design pass…")
    req = GenerateRequest(
        messages=[{"role": "user", "content": prompts.edit_brief(design.polish_request(missing) + "\n\n" + craft, html)}],
        system=prompts.system_prompt("website_build", role="polisher"), max_tokens=max(SITE_TOKENS, _max_out(ctx)),
        difficulty="medium", intent="website_build", role="polisher", metadata={**_meta(ctx, "pipeline"), "previous_html": html},
    )
    started = time.monotonic()
    try:
        if solo:
            res = await ex.run(req, candidates, lane="polish", stream=False, announce=False, exclusive=True)
        else:
            res = await ex.run(req, _cloud_first(candidates, drop_local=True)[:8], lane="polish", stream=False,
                               announce=False, max_attempts=2)
    except AllModelsFailed:
        em.emit("subtask", id="polish", role="editor", status="failed")
        return html
    em.emit("subtask", id="polish", role="editor", status="done", model=model_public(res.model),
            ms=int((time.monotonic() - started) * 1000))
    polished = site.extract_html(res.text)
    if not polished or len(polished) < len(html) * 0.7:
        return html
    polished, _ = site.finalize_html(polished)
    polished = _real_images(ctx, polished, [])
    if design.richness(polished, ctx.photos)[0] <= score:
        return html
    team.append({"role": "editor", "model": res.model.display_name, "ms": res.latency_ms})
    ctx.notes.append("The first version looked plain, so it got a design pass before delivery.")
    return polished


async def run_solo_website(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    """A website built by the model the user picked, alone: it plans, writes and codes the page itself."""
    builder = _solo(ctx, task="website_build", role="coder", output_tokens=12_000)
    _announce(ctx, em, builder, "pipeline")
    model = builder[0].model
    em.emit("plan", steps=[{"id": "code", "role": "coder", "title": "Design and build the page", "model": model_public(model)}])
    craft = await _craft(ctx, em)
    em.emit("subtask", id="code", role="coder", status="running", model=model_public(model))
    em.step("coding", f"{model.display_name}, the model you picked, is building the page…")
    req = GenerateRequest(
        messages=ctx.messages(prompts.team_brief(ctx.user_content(), craft=craft)),
        system=prompts.system_prompt("website_build", role="builder"), max_tokens=max(SITE_TOKENS, _max_out(ctx)),
        difficulty=ctx.difficulty, intent="website_build", role="coder", metadata=_meta(ctx, "pipeline"),
    )
    started = time.monotonic()
    res = await ex.run(req, builder, exclusive=True)
    res = await _finish_page(ctx, em, ex, req, res, builder, solo=True)
    em.emit("subtask", id="code", role="coder", status="done", model=model_public(res.model),
            ms=int((time.monotonic() - started) * 1000))
    team = [{"role": "coder", "model": res.model.display_name, "ms": res.latency_ms}]
    html = site.extract_html(res.text)
    if not html:
        ctx.notes.append(f"{model.display_name} didn't return a complete HTML page.")
        return StrategyResult(res.text, res.model, router.PICKED, team=team, finish_reason=res.finish_reason)
    html, fixes = site.finalize_html(html)
    html = _real_images(ctx, html, fixes)
    if fixes:
        ctx.notes.append("Auto-repaired: " + ", ".join(fixes) + ".")
    if res.finish_reason != "length":
        html = await _polish(ctx, em, ex, html, craft, builder, solo=True, team=team)
    content = _site_content(_summary_of(res.text), html)
    if content != res.text:
        em.replace(content)
    return StrategyResult(content, res.model, router.PICKED,
                          artifact={"type": "website", "title": site.site_title(html), "issues": site.static_review(html)},
                          team=team, finish_reason=res.finish_reason)


async def _repair_app(ctx: ChatContext, em: Emitter, ex: Executor, html: str, candidates: list[router.Candidate],
                      *, solo: bool, team: list[dict[str, Any]]) -> str:
    """An app whose script throws on load (an element or object it never created) shows a dead screen: fix it once
    before delivery. Found by reading the code; nothing generated is run on the server."""
    problems = site.app_problems(html)
    if not problems or ctx.remaining() < 60 or ctx.stopped:
        return html
    found = "; ".join(problems)
    em.emit("subtask", id="check", role="reviewer", status="running", model=model_public(candidates[0].model))
    em.step("reviewing", f"Found a bug that would stop the app: {found}. Fixing it…")
    ask = (f"This app breaks on load: {found}. Fix it (add the missing markup or create the missing object, or correct "
           "the code that uses it) so every screen renders and every button works, and check the rest of the script "
           "for the same kind of mistake. Keep the design and features.")
    req = GenerateRequest(
        messages=[{"role": "user", "content": prompts.edit_brief(ask, html)}],
        system=prompts.system_prompt("website_build", role="editor"), max_tokens=max(SITE_TOKENS, _max_out(ctx)),
        difficulty="medium", intent="website_build", role="editor", metadata={**_meta(ctx, "pipeline"), "previous_html": html},
    )
    started = time.monotonic()
    try:
        if solo:
            res = await ex.run(req, candidates, lane="polish", stream=False, announce=False, exclusive=True)
        else:
            res = await ex.run(req, _cloud_first(candidates, drop_local=True)[:8], lane="polish", stream=False,
                               announce=False, max_attempts=3)
    except AllModelsFailed:
        em.emit("subtask", id="check", role="reviewer", status="failed")
        ctx.notes.append(f"Found a bug that may stop the app ({found}), and no model was free to fix it.")
        return html
    em.emit("subtask", id="check", role="reviewer", status="done", model=model_public(res.model),
            ms=int((time.monotonic() - started) * 1000))
    fixed = site.extract_html(res.text)
    if not fixed or len(fixed) < len(html) * 0.6:
        return html
    fixed, _ = site.finalize_html(fixed)
    if len(site.app_problems(fixed)) >= len(problems):
        return html
    team.append({"role": "reviewer", "model": res.model.display_name, "ms": res.latency_ms})
    ctx.notes.append(f"Checked before delivery and fixed: {found}.")
    return fixed


async def run_app(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    """A working app (a fitness tracker, a budget planner, a game): one strong coder builds the whole thing, without
    the marketing-site team, then it is checked for a blank screen and repaired once."""
    solo = bool(ctx.pinned_model)
    if solo:
        builder = _solo(ctx, task="website_build", role="coder", output_tokens=12_000)
    else:
        builder = _rank(ctx, task="website_build", role="coder", output_tokens=12_000)
    _announce(ctx, em, builder, "pipeline")
    model = builder[0].model
    em.emit("plan", steps=[{"id": "code", "role": "coder", "title": "Build the app", "model": model_public(model)},
                           {"id": "check", "role": "reviewer", "title": "Check that it works", "model": model_public(model)}])
    em.emit("subtask", id="code", role="coder", status="running", model=model_public(model))
    em.step("coding", f"{model.display_name} is building the app: its screens, saved data and controls…")
    req = GenerateRequest(
        messages=ctx.messages(prompts.team_brief(ctx.user_content())),
        system=prompts.system_prompt("website_build", role="app_builder"), max_tokens=max(SITE_TOKENS, _max_out(ctx)),
        difficulty=ctx.difficulty, intent="website_build", role="coder", metadata=_meta(ctx, "pipeline"),
    )
    started = time.monotonic()
    if solo:
        res = await ex.run(req, builder, exclusive=True)
        later = builder
    else:
        res = await ex.run(req, _pool(builder), max_attempts=AUTO_ATTEMPTS, local_last_resort=True)
        later = _cloud_first(builder, drop_local=True)
    res = await _finish_page(ctx, em, ex, req, res, later, solo=solo)
    em.emit("subtask", id="code", role="coder", status="done", model=model_public(res.model),
            ms=int((time.monotonic() - started) * 1000))
    team: list[dict[str, Any]] = [{"role": "coder", "model": res.model.display_name, "ms": res.latency_ms}]
    html = site.extract_html(res.text)
    if not html:
        ctx.notes.append(f"{res.model.display_name} didn't return a complete app.")
        return StrategyResult(res.text, res.model, router.PICKED, team=team, finish_reason=res.finish_reason)
    html, fixes = site.finalize_html(html)
    if any("<script>" in f for f in fixes):
        ctx.notes.append("The app was cut off before its script ended, so some screens or buttons may not work. "
                         "Ask for it again to get a complete build.")
    elif fixes:
        ctx.notes.append("Auto-repaired: " + ", ".join(fixes) + ".")
    html = await _repair_app(ctx, em, ex, html, later, solo=solo, team=team)
    content = _site_content(_summary_of(res.text), html)
    if content != res.text:
        em.replace(content)
    return StrategyResult(content, res.model, router.PICKED,
                          artifact={"type": "website", "title": site.site_title(html, "App"), "issues": site.static_review(html)},
                          team=team, finish_reason=res.finish_reason)


async def run_website(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    if wants_app(ctx.request_text()):
        return await run_app(ctx, em, ex)
    if ctx.pinned_model:
        return await run_solo_website(ctx, em, ex)
    coder_r = _rank(ctx, task="website_build", role="coder", output_tokens=12_000)
    planner_r = _rank(ctx, task="document", role="planner", output_tokens=900)
    copy_r = _rank(ctx, task="document", role="copywriter", output_tokens=1_400)
    design_r = _rank(ctx, task="website_build", role="designer", output_tokens=1_000)
    review = ctx.difficulty == "hard"
    review_r = _rank(ctx, task="code", role="reviewer", output_tokens=700, required=False) if review else []
    _announce(ctx, em, coder_r, "pipeline")

    steps = [
        {"id": "plan", "role": "planner", "title": "Plan the site", "model": model_public(planner_r[0].model)},
        {"id": "copy", "role": "copywriter", "title": "Write the copy", "model": model_public(copy_r[0].model)},
        {"id": "design", "role": "designer", "title": "Design the look", "model": model_public(design_r[0].model)},
        {"id": "code", "role": "coder", "title": "Build the page", "model": model_public(coder_r[0].model)},
    ]
    if review_r:
        steps.append({"id": "review", "role": "reviewer", "title": "Review & fix", "model": model_public(review_r[0].model)})
    em.emit("plan", steps=steps)
    meta = _meta(ctx, "pipeline")
    request = ctx.user_content()
    team: list[dict[str, Any]] = []
    craft = await _craft(ctx, em)

    # 1. Plan
    em.step("planning", f"{planner_r[0].model.display_name} is planning the site…")
    plan_req = GenerateRequest(messages=ctx.messages(prompts.team_brief(request, craft=design.direction_block(
                                   design.pick(ctx.request_text())))),
                               system=prompts.system_prompt("website_build", role="planner"),
                               max_tokens=900, difficulty="medium", intent="website_build", role="planner", metadata=meta)
    plan_res = await _helper(ex, em, "plan", "planner", plan_req, planner_r, ctx)
    plan_text = plan_res.text if plan_res else ""
    if plan_res:
        team.append({"role": "planner", "model": plan_res.model.display_name, "ms": plan_res.latency_ms})
        em.emit("plan", steps=steps, text=plan_text)

    # 2. Copy and design in parallel
    em.step("designing", f"{copy_r[0].model.display_name} writes the copy while {design_r[0].model.display_name} designs the look…")
    brief = prompts.team_brief(request, plan_text, craft=design.direction_block(design.pick(ctx.request_text())))
    copy_req = GenerateRequest(messages=[{"role": "user", "content": brief}],
                               system=prompts.system_prompt("website_build", role="copywriter"), max_tokens=1_400,
                               difficulty="medium", intent="website_build", role="copywriter", metadata=meta)
    design_req = GenerateRequest(messages=[{"role": "user", "content": brief}],
                                 system=prompts.system_prompt("website_build", role="designer"), max_tokens=1_000,
                                 difficulty="medium", intent="website_build", role="designer", metadata=meta)
    copy_res, design_res = await asyncio.gather(
        _helper(ex, em, "copy", "copywriter", copy_req, copy_r, ctx),
        _helper(ex, em, "design", "designer", design_req, design_r, ctx),
    )
    for role, res in (("copywriter", copy_res), ("designer", design_res)):
        if res:
            team.append({"role": role, "model": res.model.display_name, "ms": res.latency_ms})

    # 3. Code (streamed to the chat)
    coder = coder_r[0].model.display_name
    em.emit("subtask", id="code", role="coder", status="running", model=model_public(coder_r[0].model))
    em.step("coding", f"{coder} is building the page…")
    full_brief = prompts.team_brief(request, plan_text, copy_res.text if copy_res else "",
                                    design_res.text if design_res else "", craft=craft)
    code_req = GenerateRequest(messages=ctx.messages(full_brief), system=prompts.system_prompt("website_build", role="coder"),
                               max_tokens=max(SITE_TOKENS, _max_out(ctx)), difficulty=ctx.difficulty, intent="website_build",
                               role="coder", metadata=meta)
    started = time.monotonic()
    code_res = await ex.run(code_req, _pool(coder_r), max_attempts=AUTO_ATTEMPTS, local_last_resort=True)
    code_res = await _finish_page(ctx, em, ex, code_req, code_res, _cloud_first(coder_r, drop_local=True), solo=False)
    em.emit("subtask", id="code", role="coder", status="done", model=model_public(code_res.model),
            ms=int((time.monotonic() - started) * 1000))
    team.append({"role": "coder", "model": code_res.model.display_name, "ms": code_res.latency_ms})

    html = site.extract_html(code_res.text)
    if not html:
        ctx.notes.append("The coder didn't return a complete HTML page.")
        return StrategyResult(code_res.text, code_res.model, coder_r[0].reason, team=team, finish_reason=code_res.finish_reason)
    html, fixes = site.finalize_html(html)
    html = _real_images(ctx, html, fixes)
    if fixes:
        ctx.notes.append("Auto-repaired: " + ", ".join(fixes) + ".")
    issues = site.static_review(html)
    summary = _summary_of(code_res.text)

    # 4. Review + repair (hard builds, or when the file came back truncated)
    if review_r or "closed <html>" in fixes:
        review_r = review_r or _rank(ctx, task="code", role="reviewer", output_tokens=700, required=False)
    if review_r:
        em.step("reviewing", f"{review_r[0].model.display_name} is reviewing the page…")
        review_req = GenerateRequest(
            messages=[{"role": "user", "content": f"{prompts.team_brief(request, plan_text)}\n\n## Website\n```html\n{html}\n```"}],
            system=prompts.system_prompt("website_build", role="reviewer"), max_tokens=700, difficulty="easy",
            intent="website_build", role="reviewer", metadata=meta,
        )
        review_res = await _helper(ex, em, "review", "reviewer", review_req, review_r, ctx)
        verdict = parse_verdict(review_res.text) if review_res else None
        if review_res:
            team.append({"role": "reviewer", "model": review_res.model.display_name, "ms": review_res.latency_ms})
        problems = (verdict["issues"] if verdict and not verdict["ok"] else []) + issues
        if problems:
            editor_r = _rank(ctx, task="website_build", role="editor", output_tokens=12_000, required=False)
            if editor_r:
                em.step("repairing", f"{editor_r[0].model.display_name} is fixing {len(problems)} issue(s)…")
                fix_req = GenerateRequest(
                    messages=[{"role": "user", "content": prompts.edit_brief("Fix these issues:\n- " + "\n- ".join(problems), html)}],
                    system=prompts.system_prompt("website_build", role="editor"), max_tokens=max(SITE_TOKENS, _max_out(ctx)),
                    difficulty="medium", intent="website_build", role="editor", metadata={**meta, "previous_html": html},
                )
                fix_res = await _helper(ex, em, "repair", "editor", fix_req, editor_r, ctx)
                fixed = site.extract_html(fix_res.text) if fix_res else None
                if fixed and len(fixed) > len(html) * 0.6:
                    html, _ = site.finalize_html(fixed)
                    ctx.notes.append(f"Reviewer found {len(problems)} issue(s); they were fixed before delivery.")
                    team.append({"role": "editor", "model": fix_res.model.display_name, "ms": fix_res.latency_ms})
                    issues = site.static_review(html)

    if code_res.finish_reason != "length":
        polish_r = _rank(ctx, task="website_build", role="editor", output_tokens=12_000, required=False)
        if polish_r:
            html = await _polish(ctx, em, ex, html, craft, polish_r, solo=False, team=team)
            issues = site.static_review(html)

    content = _site_content(summary, html)
    if content != code_res.text:
        em.replace(content)
    title = site.site_title(html)
    return StrategyResult(content, code_res.model, coder_r[0].reason,
                          artifact={"type": "website", "title": title, "issues": issues}, team=team,
                          finish_reason=code_res.finish_reason)


async def run_website_edit(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    solo = bool(ctx.pinned_model)
    editor_r = (_solo(ctx, task="website_build", role="editor", output_tokens=12_000) if solo
                else _rank(ctx, task="website_build", role="editor", output_tokens=12_000))
    _announce(ctx, em, editor_r, "website_edit")
    em.emit("plan", steps=[{"id": "edit", "role": "editor", "title": "Apply your change", "model": model_public(editor_r[0].model)}])
    em.step("editing", f"{editor_r[0].model.display_name} is editing your site…")
    previous = ctx.previous_html or ""
    req = GenerateRequest(
        messages=ctx.messages(prompts.edit_brief(ctx.user_content(), previous)),
        system=prompts.system_prompt("website_build", role="editor"), max_tokens=max(SITE_TOKENS, _max_out(ctx)),
        difficulty=ctx.difficulty, intent="website_build", role="editor",
        metadata=_meta(ctx, "website_edit", previous_html=previous),
    )

    async def ask(r: GenerateRequest) -> ExecResult:
        if solo:
            return await ex.run(r, editor_r, exclusive=True)
        return await ex.run(r, _pool(editor_r), max_attempts=AUTO_ATTEMPTS, local_last_resort=True)

    # Only the parts that change: much quicker than the whole page again, and nothing else on it can get lost.
    res = await ask(replace(req, system=prompts.system_prompt("website_build", role="patcher")))
    changed, done, failed = site.apply_edits(previous, res.text)
    if done and not failed:
        html: str | None = changed
    else:
        html = site.extract_html(res.text)  # it wrote the whole page after all
        if not html and ctx.remaining() > 60 and not ctx.stopped:
            em.step("editing", "Some of the changes didn't fit, so the page is being written again as a whole…")
            em.replace("")
            res = await ask(req)
            html = site.extract_html(res.text)
        if html:
            html, back = site.keep_sections(previous, html, ctx.request_text())
            if back:
                ctx.notes.append("Kept the sections the rewrite had left out: " + ", ".join(back) + ".")
    if not html:
        ctx.notes.append("The editor didn't return an updated page, so the previous version is unchanged.")
        return StrategyResult(res.text, res.model, editor_r[0].reason, finish_reason=res.finish_reason)
    html, fixes = site.finalize_html(html)
    if fixes:
        ctx.notes.append("Auto-repaired: " + ", ".join(fixes) + ".")
    content = _site_content(_summary_of(res.text), html)
    if content != res.text:
        em.replace(content)
    return StrategyResult(content, res.model, editor_r[0].reason,
                          artifact={"type": "website", "title": site.site_title(html), "issues": site.static_review(html)},
                          team=[{"role": "editor", "model": res.model.display_name, "ms": res.latency_ms}],
                          finish_reason=res.finish_reason)


# --------------------------------------------------------------------- compare
async def run_compare(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    out_tokens = min(4_000, _max_out(ctx))
    ranked = _rank(ctx, role="compare", output_tokens=out_tokens)
    lanes = router.pick_team(ranked, 2 if ctx.is_guest else 3, min_ratio=0.0)
    _announce(ctx, em, ranked, "compare")
    chosen = {c.model.id for c in lanes}
    em.emit("plan", compare=True, steps=[
        {"id": f"compare-{i}", "role": "compare", "title": c.model.display_name, "model": model_public(c.model)}
        for i, c in enumerate(lanes)
    ])
    em.step("comparing", "Asking " + ", ".join(c.model.display_name for c in lanes) + " at the same time…")

    async def lane(index: int, cand: router.Candidate) -> dict[str, Any]:
        lane_id = f"compare-{index}"
        pool = [cand] + [c for c in ranked if c.model.id not in chosen]
        req = GenerateRequest(
            messages=ctx.messages(), system=prompts.system_prompt(ctx.intent), max_tokens=out_tokens,
            difficulty=ctx.difficulty, intent=ctx.intent, role="main", metadata=_meta(ctx, "compare"),
        )
        try:
            res = await ex.run(req, pool, lane=lane_id, max_attempts=2)
        except AllModelsFailed:
            return {"lane": lane_id, "model": model_public(cand.model), "text": "", "error": "This model couldn't answer right now."}
        return {"lane": lane_id, "model": model_public(res.model), "text": res.text, "ms": res.latency_ms,
                "ttft_ms": res.ttft_ms, "tokens": res.usage.output_tokens}

    results = await asyncio.gather(*(lane(i, c) for i, c in enumerate(lanes)))
    answered = [r for r in results if r.get("text")]
    if not answered:
        raise AllModelsFailed(None, len(lanes))
    content = "\n\n".join(f"### {r['model']['name']}\n\n{r['text'] or '_No answer_'}" for r in results)
    first = registry.models.get(answered[0]["model"]["id"]) or lanes[0].model
    return StrategyResult(content, first, "side-by-side comparison", lanes=results)


# ----------------------------------------------------------------------- image
_MEDIA_URL = re.compile(r"/api/engine/media/[a-f0-9]{32}\.(mp4|png|jpg|webp|svg)")
_CHANGE_ASK = re.compile(
    r"^\s*(?:(?:ok(?:ay)?|now|and|but|so|also|please|can you|could you|lumisk)[,.]?\s+)*"
    r"(?:make (?:it|this|that|the|them|one|another|a new one)|change|use|turn it|add|remove|put|give it|try (?:it )?again|redo|do it again|again"
    r"|(?:a bit |much )?(?:shorter|longer|faster|slower|brighter|darker|bigger|smaller|calmer)|more|less|without|with|in (?:portrait|landscape|square)"
    r"|portrait|landscape|square|vertical|same|another|one more|instead)\b", re.I)


def media_follow_up(history: list[dict[str, Any]], text: str) -> tuple[str, str] | None:
    """("video" | "image", what was asked for so far) when this message changes the picture or video just made:
    "make it portrait", "use blue colours", "shorter". None for anything else."""
    if len(text) > 400 or not _CHANGE_ASK.search(text):
        return None
    for i in range(len(history) - 1, -1, -1):
        turn = history[i]
        if turn.get("role") != "assistant":
            continue
        content = str(turn.get("content") or "")
        found = _MEDIA_URL.search(content)
        if not found:
            return None  # the last answer wasn't a picture or a video
        kind = "video" if found.group(1) == "mp4" or "-second video" in content else "image"
        asks: list[str] = []
        for earlier in reversed(history[:i]):  # back to the first request, keeping each change asked since
            if earlier.get("role") != "user":
                continue
            said = str(earlier.get("content") or "").strip()[:800]
            asks.insert(0, said)
            if not _CHANGE_ASK.search(said) or len(asks) >= 4:
                break
        return (kind, "\n".join(f"- {a}" for a in asks)) if asks else None
    return None


def _wanted(ctx: ChatContext) -> str:
    """The request, with what came before when it changes the last picture or video."""
    if not ctx.media_base:
        return ctx.prompt
    return f"What was asked for before:\n{ctx.media_base}\n\nNow make it again with this change: {ctx.prompt}"


MEDIA_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/svg+xml": "svg", "video/mp4": "mp4"}


async def _keep_media(ctx: ChatContext, data: bytes, mime: str) -> str:
    name = f"{uuid.uuid4().hex}.{MEDIA_EXT.get(mime, 'png')}"
    await filestore.save(filestore.MEDIA, name, data, owner=ctx.user_id)
    return f"/api/engine/media/{name}"


async def _write(ctx: ChatContext, ex: Executor, ask: str, *, max_tokens: int, role: str = "designer") -> tuple[str, ModelSpec] | None:
    """One plain answer from a good text model (an SVG, a storyboard), or None when none can answer."""
    ranked = [c for c in _rank(ctx, task="code", role=role, output_tokens=max_tokens, required=False)]
    if not ranked:
        return None
    req = GenerateRequest(messages=[{"role": "user", "content": ask}], system=prompts.system_prompt("code", role=role),
                          max_tokens=max_tokens, temperature=0.6, difficulty="medium", intent="code", role=role,
                          metadata=_meta(ctx, "image"))
    try:
        res = await ex.run(req, ranked[:6], lane="media", stream=False, announce=False, max_attempts=3)
    except Exception:  # noqa: BLE001 - the caller says it couldn't
        return None
    return res.text, res.model


async def _paint(ctx: ChatContext, ex: Executor, prompt: str, ranked: list[router.Candidate], attempts: int) -> tuple[Any, ModelSpec] | None:
    try:
        return await ex.run_image(prompt, ranked, max_attempts=attempts)
    except Exception:  # noqa: BLE001 - no picture model could: the code drawing takes over
        return None


async def run_image(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    solo = bool(ctx.pinned_model)  # the user picked an image model: only it paints
    ranked = _solo(ctx, task="image", role="image") if solo else _rank(ctx, task="image", role="image", required=False)
    real = ranked if solo else [c for c in ranked if not c.model.is_mock]
    if ranked:
        _announce(ctx, em, ranked, "image")
    prompt = _wanted(ctx)
    if ctx.image_notes:  # "make this photo a watercolour": describe the reference for the image model
        prompt = f"{prompt}\n\nReference image (described): {ctx.image_notes}"[:3_500]
    alt = re.sub(r"\s+", " ", ctx.prompt).strip()[:160] or "Generated image"
    painted = None
    if real:
        em.step("painting", f"{real[0].model.display_name} is creating your image…")
        painted = await _paint(ctx, ex, prompt, real if solo else real[:AUTO_ATTEMPTS - 2], 2 if solo else 4)
    note, how = "", ""
    if painted is None and not solo:  # no picture model could: draw it with code instead
        em.step("painting", "No picture model is free right now, so I'm drawing it with code…")
        drawn = await _write(ctx, ex, media_make.DRAW_SVG.format(prompt=prompt[:2_000]), max_tokens=7_000)
        if drawn is not None:
            try:
                svg = media_make.clean_svg(drawn[0])
                painted = (type("Drawn", (), {"data": svg.encode(), "mime": "image/svg+xml"})(), drawn[1])
                how = " (drawn with code, as no picture model was free)"
            except media_make.NotAPicture:
                painted = None
    if painted is None:
        mock = [c for c in ranked if c.model.is_mock]
        if not mock:
            raise AllModelsFailed(None, len(ranked))
        painted = await ex.run_image(prompt, mock, max_attempts=2)
        note = " This is a simulated placeholder artwork: connect an image model for real images."
    image, model = painted
    url = await _keep_media(ctx, image.data, image.mime)
    em.emit("image", url=url, mime=image.mime, alt=alt, model=model_public(model))
    content = f"![{alt.replace(']', ')')}]({url})\n\n*Made by {model.display_name}{how}.{note}*"
    return StrategyResult(content, model, ranked[0].reason if ranked else "drawn with code",
                          images=[{"url": url, "mime": image.mime, "alt": alt}])


# ----------------------------------------------------------------------- video
VIDEO_PICTURES = 4  # scenes that get a painted background (each one is a picture-model call)


async def run_video(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    """A short video without a video model: a storyboard from a text model, pictures for its scenes when a picture
    model is free, and Lumisk's own renderer for the frames (ffmpeg makes the MP4)."""
    em.step("planning", "Planning the scenes…")
    wanted = _wanted(ctx)
    plan = await _write(ctx, ex, media_make.STORYBOARD.format(prompt=wanted[:3_000]), max_tokens=2_500, role="planner")
    board = media_make.parse_storyboard(plan[0] if plan else "", wanted)
    painters = [c for c in _rank(ctx, task="image", role="image", required=False) if not c.model.is_mock]
    painted = 0
    if painters:
        for scene in [s for s in board.scenes if s.picture][:VIDEO_PICTURES]:
            em.step("painting", f"Painting scene {painted + 1}: {scene.text[:60]}…")
            got = await _paint(ctx, ex, f"{scene.picture}. Cinematic, no text, no letters.", painters[:3], 2)
            if got is None:
                break  # the picture models are busy: the rest get colour backgrounds
            try:
                from PIL import Image
                import io as _io
                scene.background = Image.open(_io.BytesIO(got[0].data))
                scene.background.load()
                painted += 1
            except Exception:  # noqa: BLE001 - an unreadable picture: a colour background instead
                scene.background = None
    em.step("rendering", f"Putting together {len(board.scenes)} scenes ({int(board.seconds)} seconds)…")
    data, mime = await asyncio.to_thread(media_make.render, board)
    url = await _keep_media(ctx, data, mime)
    title = board.title.replace("]", ")")
    em.emit("video", url=url, mime=mime, alt=title)
    model = plan[1] if plan else None
    how = f"{painted} scenes painted by a picture model, " if painted else ""
    content = (f"![{title}]({url})\n\n*A {int(board.seconds)}-second video made with code: {how}words and movement by Lumisk's "
               f"renderer{' from a plan by ' + model.display_name if model else ''}.*\n\n"
               "Say what to change (the words, colours, length, or portrait for shorts) and I'll make it again.")
    return StrategyResult(content, model, "a storyboard drawn by Lumisk's renderer")


# ---------------------------------------------------------------- image notes
def needs_image_notes(ctx: ChatContext) -> bool:
    """Team strategies work from a vision model's notes instead of the images themselves. A picked model
    never gets help from another model: the chat route only lets images through to one that can see."""
    if not ctx.images or ctx.pinned_model:
        return False
    return ctx.strategy != "single"


VISION_LIMIT_S = 75.0  # looking at the pictures may take this long, all models together
WORKS_WITHOUT_PICTURE = {"pipeline", "website_edit", "agent"}  # there is still something to make from the words


async def describe_images(ctx: ChatContext, em: Emitter, ex: Executor) -> None:
    """Turn the pictures into words for the models that work on the request. When nobody can look at them right
    now, a site or an agent job goes on from the user's words and says so, instead of failing as a whole."""
    try:
        async with asyncio.timeout(VISION_LIMIT_S):
            await _look(ctx, em, ex)
    except (AllModelsFailed, router.NoModelAvailable, TimeoutError) as exc:
        if ctx.strategy not in WORKS_WITHOUT_PICTURE or not ctx.prompt.strip():
            if isinstance(exc, TimeoutError):
                raise AllModelsFailed(ProviderError("timeout", "nobody could read the image in time"), 1) from None
            raise
        count = len(ctx.images)
        ctx.context_blocks.append(prompts.image_missing_block(count))
        ctx.images = []
        ctx.notes.append(f"No model could read the image{'s' if count > 1 else ''} right now, so this was made from your words only.")
        em.step("vision", f"Nobody can read the image{'s' if count > 1 else ''} right now. Going on from your words…")


async def _look(ctx: ChatContext, em: Emitter, ex: Executor) -> None:
    task = ctx.intent if ctx.intent not in ("image", "website_build", "video", "audio") else "chat"
    ranked = _rank(ctx, task=task, role="vision", output_tokens=1_500)
    count = len(ctx.images)
    em.step("vision", f"{ranked[0].model.display_name} is reading your image{'s' if count > 1 else ''}…")
    req = GenerateRequest(
        messages=ctx.messages(f"The user's request: {ctx.request_text()}", with_history=False),
        system=prompts.system_prompt(ctx.intent, role="vision"), max_tokens=1_500, difficulty="medium",
        intent=ctx.intent, role="vision", metadata=_meta(ctx, ctx.strategy),
    )
    res = await ex.run(req, ranked[:12], lane="vision", stream=False, announce=False, max_attempts=4, patient=True)
    ctx.image_notes = res.text.strip()
    ctx.context_blocks.append(prompts.image_notes_block(ctx.image_notes, count))
    ctx.images = []  # everyone after this works from the notes
    ctx.notes.append(f"{res.model.display_name} read the image{'s' if count > 1 else ''} for the other models.")
    em.step("vision", f"{res.model.display_name} described the image{'s' if count > 1 else ''}.")


async def run_agent(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    """Agent mode (terminal, files, web) lives in app/agent; imported here on first use (it imports this module)."""
    from ..agent.loop import run_agent as agent_run

    return await agent_run(ctx, em, ex)


async def run_research(ctx: ChatContext, em: Emitter, ex: Executor) -> StrategyResult:
    from .research import run_research as research_run

    return await research_run(ctx, em, ex)


STRATEGIES = {
    "single": run_single,
    "research": run_research,
    "fusion": run_fusion,
    "pipeline": run_website,
    "website_edit": run_website_edit,
    "compare": run_compare,
    "image": run_image,
    "video": run_video,
    "agent": run_agent,
}


# ------------------------------------------------------------------ code check
async def check_code(ctx: ChatContext, em: Emitter, ex: Executor, result: StrategyResult) -> None:
    """Parse the Python/JSON blocks in the answer (never run them); another model repairs any that don't parse."""
    if (not settings.code_check or result.model is None or result.refusal or ctx.stopped
            or ctx.strategy not in ("single", "fusion") or not result.content.strip()):
        return
    checked = codecheck.checkable(result.content)
    if not checked:
        return
    broken = codecheck.find_broken(result.content)
    result.code_check = {"checked": checked, "broken": len(broken), "fixed": 0}
    if not broken:
        return
    errors = "; ".join(b.error for b in broken)
    solo = bool(ctx.pinned_model)
    if solo:  # the picked model fixes its own code; no other model steps in
        try:
            ranked = _solo(ctx, task="code", role="repair", output_tokens=2_000)
        except router.NoModelAvailable:
            ranked = []
    else:
        ranked = (_rank(ctx, task="code", role="repair", exclude={result.model.id}, output_tokens=2_000, required=False)
                  or _rank(ctx, task="code", role="repair", output_tokens=2_000, required=False))
    if not ranked or ctx.remaining() < 20:
        ctx.notes.append(f"{len(broken)} code block(s) don't parse ({errors}). Check them before running.")
        return
    em.step("checking", f"{len(broken)} code block(s) don't parse ({errors}). "
                        f"{ranked[0].model.display_name} is fixing them…")

    async def repair(block: codecheck.Block) -> tuple[ExecResult, str | None] | None:
        req = GenerateRequest(
            messages=[{"role": "user", "content": prompts.repair_brief(block.lang, block.code, block.error, ctx.request_text())}],
            system=prompts.system_prompt("code", role="repair"),
            max_tokens=max(800, min(8_000, len(block.code) // 3 + 400)), difficulty="medium", intent="code",
            role="repair", metadata=_meta(ctx, ctx.strategy, lang=block.lang, code=block.code),
        )
        try:
            res = await ex.run(req, ranked[:3], lane=f"repair-{block.start}", stream=False, announce=False,
                               max_attempts=1 if solo else 2, exclusive=solo)
        except AllModelsFailed:
            return None
        return res, codecheck.accept_fix(block, codecheck.extract_fix(res.text, block.lang))

    try:
        outcomes = await asyncio.wait_for(asyncio.gather(*(repair(b) for b in broken)),
                                          timeout=max(8.0, min(60.0, ctx.remaining() - 8)))
    except asyncio.TimeoutError:
        outcomes = [None] * len(broken)
    fixes = [(block, out[1]) for block, out in zip(broken, outcomes) if out and out[1]]
    if fixes:
        fixer = next(out[0].model.display_name for out in outcomes if out and out[1])
        result.content = codecheck.splice(result.content, fixes)
        em.replace(result.content)
        result.code_check.update(fixed=len(fixes), model=fixer)
        em.step("checked", f"{fixer} fixed {len(fixes)} code block(s) so they parse.")
    left = len(broken) - len(fixes)
    if left:
        ctx.notes.append(f"{left} code block(s) still don't parse after a repair attempt. Check them before running.")


# -------------------------------------------------------------------- verifier
async def verify(ctx: ChatContext, em: Emitter, ex: Executor, result: StrategyResult) -> None:
    """Hard answers get a second opinion from a different model (fast, cheap tier). Not for a model the
    user picked: checking it would mean another model working on the request."""
    works_out = NEEDS_WORKING in ctx.classification.signals
    if (ctx.pinned_model or ctx.difficulty != "hard" or not (ctx.intent in VERIFY_INTENTS or works_out) or result.model is None or result.refusal
            or ctx.strategy not in ("single", "fusion") or not result.content.strip() or ctx.remaining() < 15):
        return
    ranked = _rank(ctx, role="verifier", exclude={result.model.id}, output_tokens=600, required=False)
    if not ranked:
        return
    em.step("verifying", f"{ranked[0].model.display_name} is double-checking the answer…")
    turn: dict[str, Any] = {"role": "user", "content": prompts.verify_brief(ctx.user_content(), result.content)}
    if ctx.images:
        turn["images"] = ctx.images  # the checker needs to see what the answer is about
    req = GenerateRequest(
        messages=[turn],
        system=prompts.system_prompt(ctx.intent, role="verifier"), max_tokens=600, difficulty="easy",
        intent=ctx.intent, role="verifier", metadata=_meta(ctx, ctx.strategy),
    )
    try:
        res = await asyncio.wait_for(ex.run(req, ranked[:3], lane="verify", stream=False, announce=False, max_attempts=2),
                                     timeout=max(5.0, min(40.0, ctx.remaining() - 5)))
    except (AllModelsFailed, asyncio.TimeoutError):
        ctx.notes.append("Verification was skipped (no checker available in time).")
        return
    verdict = parse_verdict(res.text)
    if verdict is None:
        return
    result.verification = {**verdict, "model": res.model.display_name}
    em.step("verified", f"Checked by {res.model.display_name}: " + ("looks correct ✓" if verdict["ok"] else
                                                                   f"{len(verdict['issues'])} possible issue(s) flagged"))
    if not verdict["ok"] and verdict["issues"]:
        await _revise(ctx, em, ex, result, verdict["issues"])


async def _revise(ctx: ChatContext, em: Emitter, ex: Executor, result: StrategyResult, issues: list[str]) -> None:
    """The checker found something: the strongest model settles it, and replaces the answer only if it was wrong."""
    if ctx.remaining() < 20 or result.verification is None:
        return
    ranked = _cloud_first(_rank(ctx, role="synthesizer", output_tokens=_max_out(ctx), required=False), drop_local=True)
    if not ranked:
        return
    em.step("repairing", f"{ranked[0].model.display_name} is settling the checker's doubts…")
    req = GenerateRequest(
        messages=[{"role": "user", "content": prompts.revise_brief(ctx.user_content(), result.content, issues)}],
        system=prompts.system_prompt(ctx.intent, role="reviser"), max_tokens=_max_out(ctx), difficulty="hard",
        intent=ctx.intent, role="reviser", metadata=_meta(ctx, ctx.strategy),
    )
    try:
        res = await asyncio.wait_for(ex.run(req, ranked[:4], lane="revise", stream=False, announce=False, max_attempts=2),
                                     timeout=max(10.0, min(75.0, ctx.remaining() - 5)))
    except (AllModelsFailed, asyncio.TimeoutError):
        return
    better = res.text.strip()
    if re.match(r"\W*KEEP\b", better) or res.finish_reason == "length" or len(better) < min(60, len(result.content) // 4):
        result.verification["settled"] = "kept"
        em.step("verified", f"{res.model.display_name} worked it through again: the answer stands.")
        return
    if len(codecheck.find_broken(better)) > len(codecheck.find_broken(result.content)):
        return  # never swap in code that parses worse
    result.content = better
    result.model = res.model
    result.verification["settled"] = "corrected"
    result.verification["by"] = res.model.display_name
    em.replace(better)
    em.step("verified", f"{res.model.display_name} corrected the answer.")
