"use client";
import { usePlans } from "@/lib/billing";
import { cn, formatCredits, pct } from "@/lib/format";
import { CHART, ColumnChart, LineChart, usdTick } from "./charts";
import type { AdminOverview } from "./types";
import { Badge, compact, ErrorNote, Panel, RefreshButton, StatTile, usd, useAdminResource } from "./ui";

export function OverviewTab() {
  const { data, error, loading, reload } = useAdminResource<AdminOverview>("/admin/overview", 30_000);
  const plans = usePlans();

  if (!data) {
    return error ? (
      <ErrorNote message={error} />
    ) : (
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6" aria-busy="true">
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className="skeleton h-24 rounded-xl" />
        ))}
      </div>
    );
  }

  const success = data.success_rate_24h;
  const margin = data.credit_value_usd_24h - data.spend_usd_24h;
  return (
    <div className={cn("space-y-5 transition-opacity", loading && "opacity-70")}>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Last 24 hours</h1>
        {data.mock_mode && <Badge tone="amber">Simulators only: costs are simulated</Badge>}
        <span className="ml-auto text-xs text-white/40">refreshes every 30s</span>
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <ErrorNote message={error} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
        <StatTile label="Requests" value={compact(data.tasks_24h)} detail={`${data.tasks_done_24h} done · ${data.tasks_failed_24h} failed`} />
        <StatTile
          label="Success rate"
          value={success == null ? "–" : pct(success, 1)}
          tone={success != null && success < 0.9 ? "warn" : undefined}
          detail={data.model_calls_24h ? `${pct(data.model_success_24h ?? 0)} of ${data.model_calls_24h} model calls` : "no model calls yet"}
        />
        <StatTile label="Credits charged" value={formatCredits(data.credits_charged_24h)} detail={`worth ${usd(data.credit_value_usd_24h)}`} />
        <StatTile label="Model cost" value={usd(data.spend_usd_24h)} detail={`margin ${usd(margin)}`} tone={margin < 0 ? "bad" : undefined} />
        <StatTile label="Users" value={compact(data.users_total)} detail={`+${data.signups_24h} today · ${data.guests_total} guests`} />
        <StatTile label="Live" value={`${data.running_tasks} running`} detail={`${data.waiting_tasks} waiting · room for ${data.places} · ${data.providers_connected} providers · ${data.models_available} models`} />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="Requests per day" description="Last 14 days, UTC">
          <ColumnChart title="Requests per day" points={data.daily.map((d) => ({ label: d.date, value: d.tasks }))} format={compact} integer />
        </Panel>
        <Panel title="Charged vs. model cost" description="USD per day: credits charged to users vs. what providers billed">
          <LineChart
            title="Charged vs. model cost per day"
            labels={data.daily.map((d) => d.date)}
            series={[
              { name: "Charged to users", color: CHART.series1, values: data.daily.map((d) => d.credits * plans.usd_per_credit) },
              { name: "Paid to providers", color: CHART.series2, values: data.daily.map((d) => d.cost_usd) },
            ]}
            format={usd}
            tickFormat={usdTick}
          />
        </Panel>
      </div>
    </div>
  );
}
