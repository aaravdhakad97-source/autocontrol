"""Plans and credit pricing. Edit here; the landing page and paywall read it via /billing/plans.

Credits are priced from REAL provider cost with a margin:
    credits = max(minimum for the task, ceil(cost_usd * MARGIN / USD_PER_CREDIT))
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

USD_PER_CREDIT = 0.01  # 1 credit is sold for ~$0.01 on paid plans
MARGIN = 3.0  # at least 3x real API cost

# Minimum credits per task type (cheap models still cost at least this much).
MIN_CREDITS: dict[str, int] = {
    "chat": 1, "translation": 1, "other": 1, "code": 2, "debug": 2, "document": 2,
    "research": 3, "data_analysis": 3, "website_build": 20, "image": 5, "video": 40, "audio": 10,
}
# Extra floor per orchestration strategy (multi-model work costs more).
STRATEGY_MIN: dict[str, int] = {"single": 0, "fusion": 6, "compare": 4, "pipeline": 20, "website_edit": 8, "image": 5, "video": 10,
                                "agent": 5, "research": 4}
# How much to hold before a job starts (refunded/settled afterwards).
RESERVE: dict[str, int] = {"single": 8, "fusion": 24, "compare": 18, "pipeline": 60, "website_edit": 25, "image": 15, "video": 40,
                           "agent": 40, "research": 18}


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    price_month: int  # cents (per seat for team)
    price_year: int  # cents per year
    monthly_credits: int
    signup_credits: int
    daily_credits: int
    model_tiers: frozenset[str]
    max_output_tokens: int
    team_mode: bool
    priority: int
    blurb: str
    features: tuple[str, ...] = field(default_factory=tuple)
    popular: bool = False
    per_seat: bool = False
    # The same in rupees, in paise. Set by hand (not converted), so prices stay round and fair for India.
    inr_month: int = 0
    inr_year: int = 0

    def price(self, currency: str, interval: str) -> int:
        """In the currency's smallest unit (cents or paise)."""
        if currency == "inr":
            return self.inr_year if interval == "year" else self.inr_month
        return self.price_year if interval == "year" else self.price_month

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "price_month": self.price_month,
            "price_year": self.price_year,
            "inr_month": self.inr_month,
            "inr_year": self.inr_year,
            "monthly_credits": self.monthly_credits,
            "signup_credits": self.signup_credits,
            "daily_credits": self.daily_credits,
            "model_tiers": sorted(self.model_tiers),
            "max_output_tokens": self.max_output_tokens,
            "team_mode": self.team_mode,
            "blurb": self.blurb,
            "features": list(self.features),
            "popular": self.popular,
            "per_seat": self.per_seat,
        }


PLANS: dict[str, Plan] = {
    "free": Plan(
        id="free", name="Free", price_month=0, price_year=0, monthly_credits=0,
        signup_credits=50, daily_credits=10, model_tiers=frozenset({"free"}),
        max_output_tokens=8_000, team_mode=True, priority=0,
        blurb="Everything you need to try the engine.",
        features=(
            "50 credits at signup + 10 free every day",
            "Smart routing across fast, efficient models",
            "Website builder with live preview",
            "Compare mode and Team mode",
            "Chat history and share links",
        ),
    ),
    # Mini and Starter keep the free plan's daily credits: without them, Mini would give less than Free.
    "mini": Plan(
        id="mini", name="Mini", price_month=250, price_year=2_400, inr_month=19_900, inr_year=191_000,
        monthly_credits=300, signup_credits=0, daily_credits=10, model_tiers=frozenset({"free"}),
        max_output_tokens=16_000, team_mode=True, priority=0,
        blurb="A little more room, for the price of a snack.",
        features=(
            "300 credits every month + 10 free every day",
            "Longer answers (16k tokens)",
            "Bigger uploads: files up to 30 MB",
            "4 jobs at the same time",
        ),
    ),
    "starter": Plan(
        id="starter", name="Starter", price_month=500, price_year=4_800, inr_month=44_900, inr_year=431_000,
        monthly_credits=700, signup_credits=0, daily_credits=10, model_tiers=frozenset({"free", "premium"}),
        max_output_tokens=24_000, team_mode=True, priority=1,
        blurb="Premium models at a student-friendly price.",
        features=(
            "700 credits every month + 10 free every day",
            "Premium models unlocked",
            "Goes first when it's busy",
            "Longer answers (24k tokens)",
            "4 parallel jobs, 40 requests/min",
        ),
    ),
    "pro": Plan(
        id="pro", name="Pro", price_month=2_000, price_year=19_200, inr_month=149_900, inr_year=1_439_000, monthly_credits=2_000,
        signup_credits=0, daily_credits=0, model_tiers=frozenset({"free", "premium"}),
        max_output_tokens=32_000, team_mode=True, priority=1,
        blurb="For daily work that deserves the best model.",
        features=(
            "2,000 credits every month",
            "Premium models unlocked",
            "Team mode: several models on one task",
            "Goes first when it's busy",
            "Higher limits: 4 parallel jobs, 40 requests/min",
            "Longer answers (32k tokens)",
        ),
        popular=True,
    ),
    "ultra": Plan(
        id="ultra", name="Ultra", price_month=6_000, price_year=57_600, inr_month=449_900, inr_year=4_319_000, monthly_credits=8_000,
        signup_credits=0, daily_credits=0, model_tiers=frozenset({"free", "premium", "frontier"}),
        max_output_tokens=64_000, team_mode=True, priority=2,
        blurb="Maximum power for builders and heavy users.",
        features=(
            "8,000 credits every month",
            "Frontier models included",
            "First in line when it's busy",
            "Largest outputs (64k tokens)",
            "Top limits: 6 parallel jobs, 60 requests/min",
            "Agent mode: its own terminal, browser and files",
        ),
    ),
    "team": Plan(
        id="team", name="Team", price_month=3_000, price_year=28_800, inr_month=229_900, inr_year=2_207_000, monthly_credits=3_000,
        signup_credits=0, daily_credits=0, model_tiers=frozenset({"free", "premium", "frontier"}),
        max_output_tokens=64_000, team_mode=True, priority=2,
        blurb="One workspace for your whole team.",
        features=(
            "3,000 credits per seat every month",
            "Everything in Ultra",
            "One subscription and invoice for every seat",
            "Invite teammates & shared workspace (coming soon)",
            "Team admin and usage reports (coming soon)",
        ),
        per_seat=True,
    ),
}

# Guests get a few free tries on the cheap tier before signing up.
GUEST_PLAN = Plan(
    id="guest", name="Guest", price_month=0, price_year=0, monthly_credits=0, signup_credits=0,
    daily_credits=0, model_tiers=frozenset({"free"}), max_output_tokens=4_000, team_mode=False,
    priority=0, blurb="",
)

TOPUPS: list[dict] = [
    {"id": "topup_100", "credits": 100, "price_cents": 150, "price_inr": 9_900, "label": "100 credits"},
    {"id": "topup_500", "credits": 500, "price_cents": 500, "price_inr": 39_900, "label": "500 credits"},
    {"id": "topup_2000", "credits": 2_000, "price_cents": 1_800, "price_inr": 139_900, "label": "2,000 credits"},
    {"id": "topup_6000", "credits": 6_000, "price_cents": 4_800, "price_inr": 379_900, "label": "6,000 credits"},
]

REFERRAL_CREDITS = 50

# India's rule for automatic UPI payments: more than this per charge (Rs 15,000) can't renew by itself.
UPI_AUTOPAY_MAX = 1_500_000


def plan_for(plan_id: str | None, is_guest: bool = False) -> Plan:
    if is_guest:
        return GUEST_PLAN
    return PLANS.get(plan_id or "free", PLANS["free"])


def allowance(plan: Plan) -> int:
    """Reference amount for the credit ring (what a 'full tank' is for this plan)."""
    if plan.monthly_credits:
        return plan.monthly_credits
    return max(plan.signup_credits, plan.daily_credits * 5, 1)


# Strategies whose own floor replaces the task's minimum. A follow-up edit to a generated site
# keeps the website_build intent, but it is one editor call, not the four-model build that
# website_build's minimum of 20 is priced for (the pricing page says edits start at 8).
OWN_FLOOR: frozenset[str] = frozenset({"website_edit"})


def credits_for(cost_usd: float, intent: str, strategy: str) -> int:
    from_cost = math.ceil(max(0.0, cost_usd) * MARGIN / USD_PER_CREDIT - 1e-9)
    task_min = 0 if strategy in OWN_FLOOR else MIN_CREDITS.get(intent, 1)
    return max(task_min, STRATEGY_MIN.get(strategy, 0), from_cost)


def credits_for_partial(cost_usd: float) -> int:
    """A stopped request is billed for what it actually used (at least 1)."""
    return max(1, math.ceil(max(0.0, cost_usd) * MARGIN / USD_PER_CREDIT - 1e-9))
