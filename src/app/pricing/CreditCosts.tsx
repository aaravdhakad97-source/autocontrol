"use client";
import { usePlans } from "@/lib/billing";

const LABELS: Record<string, string> = {
  chat: "Chat message",
  translation: "Translation",
  code: "Code",
  debug: "Debugging",
  document: "Writing (docs, emails)",
  research: "Research",
  data_analysis: "Data analysis",
  image: "Image",
  website_build: "Full website (multi-model build)",
};

const STRATEGY: Record<string, string> = {
  fusion: "Team mode (several models + merge)",
  compare: "Compare mode (2–3 models side by side)",
  website_edit: "Website edit",
};

export function CreditCosts() {
  const data = usePlans();
  return (
    <section className="mx-auto max-w-3xl px-5 pb-8">
      <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-6">
        <h2 className="font-display text-xl font-semibold text-white">What things cost</h2>
        <p className="mt-1 text-sm text-white/50">
          Minimums per request. Long or heavy answers on expensive models can cost more — the exact amount is shown under every answer.
        </p>
        <div className="mt-5 grid gap-x-8 gap-y-2 sm:grid-cols-2">
          {Object.entries(LABELS).map(([key, label]) =>
            data.credit_costs[key] !== undefined ? (
              <div key={key} className="flex items-center justify-between border-b border-white/[0.05] py-1.5 text-sm">
                <span className="text-white/70">{label}</span>
                <span className="font-mono text-white">from {data.credit_costs[key]}</span>
              </div>
            ) : null,
          )}
          {Object.entries(STRATEGY).map(([key, label]) =>
            data.strategy_min[key] ? (
              <div key={key} className="flex items-center justify-between border-b border-white/[0.05] py-1.5 text-sm">
                <span className="text-white/70">{label}</span>
                <span className="font-mono text-white">from {data.strategy_min[key]}</span>
              </div>
            ) : null,
          )}
        </div>
        <p className="mt-4 text-xs text-white/40">
          Refer a friend and you both get {data.referral_credits} credits. Free accounts get 10 credits every day you visit.
        </p>
      </div>
    </section>
  );
}
