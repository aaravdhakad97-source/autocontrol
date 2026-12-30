"""Router scoring: difficulty-aware quality, tier gating, capabilities, pinning, team diversity."""
from __future__ import annotations

from app.engine import router
from app.providers.base import ModelSpec
from app.providers.catalog import q
from app.settings_store import DEFAULT_WEIGHTS

W = dict(DEFAULT_WEIGHTS)
FREE = {"free"}
ALL = {"free", "premium", "frontier"}


def make(mid: str, quality: float, price_in: float, price_out: float, tps: float, ttft: int, tier: str = "free",
         caps: tuple[str, ...] = ("text", "code"), provider: str | None = None, **kw) -> ModelSpec:
    provider = provider or mid.split("/")[0]
    return ModelSpec(id=mid, provider_id=provider, api_name=mid.split("/")[-1], display_name=mid, quality=q(quality),
                     price_in=price_in, price_out=price_out, speed_tps=tps, ttft_ms=ttft, tier=tier,
                     capabilities=frozenset(caps), **kw)


CHEAP_FAST = make("a/cheap-fast", 0.76, 0.05, 0.4, tps=300, ttft=250)
MID = make("b/mid", 0.86, 0.3, 2.0, tps=120, ttft=700)
FRONTIER = make("c/frontier", 0.97, 5.0, 25.0, tps=50, ttft=2500, tier="premium")
POOL = [CHEAP_FAST, MID, FRONTIER]


def test_quality_fit_shapes():
    # Easy: anything decent saturates; hard: strong preference for the best.
    assert router.quality_fit(0.75, "easy") == 1.0
    assert router.quality_fit(0.97, "hard") > 0.9
    assert router.quality_fit(0.76, "hard") < 0.25
    for difficulty in ("easy", "medium", "hard"):
        assert router.quality_fit(0.9, difficulty) >= router.quality_fit(0.7, difficulty)


def test_easy_request_prefers_fast_and_cheap(fresh_health):
    ranked = router.rank("chat", "easy", ALL, W, models=POOL)
    assert ranked[0].model is CHEAP_FAST


def test_hard_request_prefers_quality(fresh_health):
    ranked = router.rank("code", "hard", ALL, W, models=POOL)
    assert ranked[0].model is FRONTIER
    assert "quality" in ranked[0].reason


def test_free_plan_never_gets_premium(fresh_health):
    ranked = router.rank("code", "hard", FREE, W, models=POOL)
    assert FRONTIER not in [c.model for c in ranked]
    assert ranked[0].model is MID


def test_capability_filter_for_images(fresh_health):
    painter = make("d/painter", 0.9, 0, 0, tps=1, ttft=5000, caps=("image_gen",), image_price=0.04)
    ranked = router.rank("image", "medium", ALL, W, models=[*POOL, painter])
    assert [c.model for c in ranked] == [painter]
    assert router.rank("chat", "easy", ALL, W, models=[painter]) == []


def test_pinned_model_goes_first(fresh_health):
    ranked = router.rank("chat", "easy", ALL, W, models=POOL, pinned=FRONTIER.id)
    assert ranked[0].model is FRONTIER
    assert ranked[0].reason == "you picked this model"


def test_unhealthy_provider_is_skipped(fresh_health):
    from app.providers.base import ProviderError

    for _ in range(3):
        fresh_health.record_failure(CHEAP_FAST, ProviderError("server", "down", status=503))
    ranked = router.rank("chat", "easy", ALL, W, models=POOL)
    assert CHEAP_FAST not in [c.model for c in ranked]


def test_simulators_never_beat_real_cloud_models(fresh_health):
    sim = make("sim/genius", 0.99, 0, 0, tps=900, ttft=50, is_mock=True)
    ranked = router.rank("chat", "medium", ALL, W, models=[sim, MID])
    assert ranked[0].model is MID


def test_research_prefers_search_models(fresh_health):
    searcher = make("p/search", 0.86, 1.0, 1.0, tps=120, ttft=1500, caps=("text", "search"))
    plain = make("x/plain", 0.86, 1.0, 1.0, tps=120, ttft=1500)
    ranked = router.rank("research", "medium", ALL, W, models=[plain, searcher])
    assert ranked[0].model is searcher


def test_role_profiles_shift_choice(fresh_health):
    # A reviewer (helper role) goes for the fast model; the coder goes for quality.
    reviewer = router.rank("code", "medium", ALL, W, role="reviewer", models=POOL)[0].model
    coder = router.rank("code", "medium", ALL, W, role="coder", models=POOL)[0].model
    assert reviewer is not FRONTIER
    assert coder is FRONTIER


def test_team_prefers_different_providers(fresh_health):
    twin = make("b/mid-twin", 0.86, 0.3, 2.0, tps=120, ttft=700, provider="b")
    other = make("e/other", 0.85, 0.3, 2.0, tps=115, ttft=720)
    ranked = router.rank("chat", "medium", ALL, W, models=[MID, twin, other])
    team = router.pick_team(ranked, 2)
    assert len({c.model.provider_id for c in team}) == 2


def test_weights_change_the_winner(fresh_health):
    speed_first = {"quality": 0.1, "reliability": 0.1, "speed": 0.7, "cost": 0.1}
    assert router.rank("code", "hard", ALL, speed_first, models=POOL)[0].model is CHEAP_FAST
