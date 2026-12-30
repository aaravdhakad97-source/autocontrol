"use client";
/** Is it working as a business? Counted from real accounts; nothing here is an estimate. */
import { useState } from "react";
import { cn, formatPrice } from "@/lib/format";
import type { AdminBusiness } from "./types";
import { Badge, compact, ErrorNote, Panel, RefreshButton, StatTile, usd, useAdminResource } from "./ui";

const PERIODS = [7, 30, 90];

export function BusinessTab() {
  const [days, setDays] = useState(30);
  const { data, error, loading, reload } = useAdminResource<AdminBusiness>(`/admin/business?days=${days}`);
  if (!data) return error ? <ErrorNote message={error} /> : <div className="skeleton h-64 rounded-xl" aria-busy="true" />;

  const joined = data.steps[0]?.people ?? 0;
  const income = [data.income.inr > 0 && formatPrice(data.income.inr, "inr"), data.income.usd > 0 && formatPrice(data.income.usd, "usd")].filter(Boolean);
  return (
    <div className={cn("space-y-5 transition-opacity", loading && "opacity-70")}>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Business</h1>
        {data.stripe_test && <Badge tone="amber">Stripe test mode: this is practice money</Badge>}
        <div role="group" aria-label="Period" className="ml-auto flex rounded-lg border border-white/15 p-0.5 text-sm">
          {PERIODS.map((p) => (
            <button
              key={p}
              aria-pressed={days === p}
              onClick={() => setDays(p)}
              className={cn("rounded-md px-3 py-1", days === p ? "bg-white/15 text-white" : "text-white/55 hover:text-white")}
            >
              {p} days
            </button>
          ))}
        </div>
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <ErrorNote message={error} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile
          label="Income a month"
          value={income.length ? income.join(" + ") : "Nothing yet"}
          detail={data.income_unknown ? `${data.income_unknown} older plan(s) not counted: currency unknown` : "from plans running now, before fees and tax"}
        />
        <StatTile label="Paying members" value={compact(data.subscribers)} detail={data.late ? `${data.late} with a failed payment` : "with a running plan"} tone={data.late ? "warn" : undefined} />
        <StatTile label="New plans" value={compact(data.started)} detail={`in ${data.days} days`} />
        <StatTile label="Ended plans" value={compact(data.ended)} detail={data.ending ? `${data.ending} more will end` : `in ${data.days} days`} />
      </div>

      <Panel title="From signing up to paying" description={`People who signed up in the last ${data.days} days. The biggest drop is the thing to fix first.`}>
        {joined === 0 ? (
          <p className="text-sm text-white/55">Nobody signed up in this period. Demo, guest and admin accounts aren&apos;t counted.</p>
        ) : (
          <ol className="space-y-3">
            {data.steps.map((step) => (
              <li key={step.id}>
                <div className="flex items-baseline justify-between gap-3 text-sm">
                  <span className="text-white/80">{step.label}</span>
                  <span className="text-white">
                    {compact(step.people)} <span className="text-white/50">({Math.round((step.people / joined) * 100)}%)</span>
                  </span>
                </div>
                <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-white/[0.06]" aria-hidden>
                  <div className="h-full rounded-full bg-accent" style={{ width: `${(step.people / joined) * 100}%` }} />
                </div>
              </li>
            ))}
          </ol>
        )}
      </Panel>

      <Panel title="What each plan costs you" description={`AI model cost in the last ${data.days} days. A plan is healthy when 30 days of cost per person stay well under its price.`}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[34rem] text-sm">
            <thead>
              <tr className="border-b border-white/[0.08] text-left text-white/55">
                <th className="py-2 pr-3 font-normal">Plan</th>
                <th className="py-2 pr-3 text-right font-normal">Members</th>
                <th className="py-2 pr-3 text-right font-normal">Active</th>
                <th className="py-2 pr-3 text-right font-normal">Requests</th>
                <th className="py-2 pr-3 text-right font-normal">Model cost</th>
                <th className="py-2 pr-3 text-right font-normal">Cost per person</th>
                <th className="py-2 text-right font-normal">Price a month</th>
              </tr>
            </thead>
            <tbody>
              {data.plans.map((p) => (
                <tr key={p.id} className="border-b border-white/[0.05] text-white/80">
                  <td className="py-2 pr-3 text-white">{p.name}</td>
                  <td className="py-2 pr-3 text-right">{compact(p.members)}</td>
                  <td className="py-2 pr-3 text-right">{compact(p.active)}</td>
                  <td className="py-2 pr-3 text-right">{compact(p.requests)}</td>
                  <td className="py-2 pr-3 text-right">{usd(p.cost_usd)}</td>
                  <td className="py-2 pr-3 text-right">{p.cost_per_person_usd == null ? "–" : usd(p.cost_per_person_usd)}</td>
                  <td className="py-2 text-right">{p.price_usd ? usd(p.price_usd) : "Free"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
