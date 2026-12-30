"use client";
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { cn, formatMs, pct } from "@/lib/format";
import type { AdminModel } from "./types";
import { adminAction, Badge, ErrorNote, inputClass, Panel, RefreshButton, Toggle, usd, useAdminResource } from "./ui";

/** "website_build" → "websites", "data_analysis" → "data analysis" */
function taskLabel(task: string): string {
  return task === "website_build" ? "websites" : task.replace(/_/g, " ");
}

export function ModelsTab() {
  const { data, setData, error, loading, reload } = useAdminResource<{ models: AdminModel[] }>("/admin/models", 30_000);
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState("all");

  const providers = useMemo(() => Array.from(new Set((data?.models ?? []).map((m) => m.provider))).sort(), [data]);
  const models = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.models ?? []).filter(
      (m) => (provider === "all" || m.provider === provider) && (!q || m.name.toLowerCase().includes(q) || m.id.toLowerCase().includes(q)),
    );
  }, [data, query, provider]);

  async function toggle(model: AdminModel, enabled: boolean) {
    setData((d) => (d ? { models: d.models.map((m) => (m.id === model.id ? { ...m, enabled } : m)) } : d));
    const ok = await adminAction(() => api("/admin/models/toggle", { json: { model_id: model.id, enabled } }), `${model.name} ${enabled ? "enabled" : "disabled"}`);
    if (!ok) void reload();
  }

  if (!data) return error ? <ErrorNote message={error} /> : <div className="skeleton h-64 rounded-xl" aria-busy="true" />;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Models</h1>
        <span className="text-sm text-white/45">
          {data.models.filter((m) => m.enabled && !m.unavailable).length} of {data.models.length} routable
        </span>
        <span className="ml-auto" />
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <div className="flex flex-wrap gap-2">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search models" aria-label="Search models" className={cn(inputClass, "w-64")} />
        <select value={provider} onChange={(e) => setProvider(e.target.value)} aria-label="Provider" className={inputClass}>
          <option value="all">All providers</option>
          {providers.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
      </div>
      <ErrorNote message={error} />
      <Panel className={cn("overflow-hidden p-0 sm:p-0 transition-opacity", loading && "opacity-80")}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-left text-sm">
            <thead className="border-b border-white/[0.06] text-xs text-white/45">
              <tr>
                <th className="px-4 py-3 font-medium">Model</th>
                <th className="px-3 py-3 font-medium">Tier</th>
                <th className="px-3 py-3 text-right font-medium">Quality</th>
                <th className="px-3 py-3 text-right font-medium">Speed</th>
                <th className="px-3 py-3 text-right font-medium">First token</th>
                <th className="px-3 py-3 text-right font-medium">Live success</th>
                <th className="px-3 py-3 text-right font-medium">7-day calls</th>
                <th className="px-3 py-3 text-right font-medium">7-day cost</th>
                <th className="px-3 py-3 text-right font-medium">$/M in · out</th>
                <th className="px-4 py-3 font-medium">Enabled</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.05] tabular-nums">
              {models.map((m) => (
                <tr key={m.id} className={cn(!m.enabled && "opacity-50")}>
                  <td className="px-4 py-2.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-medium text-white">{m.name}</span>
                      {m.is_mock && <Badge tone="amber">sim</Badge>}
                      {m.is_local && <Badge tone="cyan">local</Badge>}
                      {m.unavailable && <Badge tone="rose">not offered by key</Badge>}
                    </div>
                    <div className="text-xs text-white/40">{m.provider}</div>
                  </td>
                  <td className="px-3 py-2.5 capitalize text-white/70">{m.tier}</td>
                  <td className="px-3 py-2.5 text-right">
                    <div className="text-white/80">{m.quality.toFixed(2)}</div>
                    {m.best_task && m.best_task !== "chat" && (
                      <div className="text-xs text-white/40">
                        best at {taskLabel(m.best_task)} {(m.quality_by_task[m.best_task] ?? 0).toFixed(2)}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right text-white/70">{m.speed_tps} tok/s</td>
                  <td className="px-3 py-2.5 text-right text-white/70">{formatMs(m.ttft_ms)}</td>
                  <td className="px-3 py-2.5 text-right text-white/70">{pct(m.live_success)}</td>
                  <td className="px-3 py-2.5 text-right text-white/70">
                    {m.usage_7d ? `${m.usage_7d.calls}${m.usage_7d.success_rate != null ? ` · ${pct(m.usage_7d.success_rate)}` : ""}` : "–"}
                  </td>
                  <td className="px-3 py-2.5 text-right text-white/70">{m.usage_7d ? usd(m.usage_7d.cost_usd) : "–"}</td>
                  <td className="px-3 py-2.5 text-right text-white/50">
                    {m.price_in || m.price_out ? `${m.price_in} · ${m.price_out}` : "free"}
                  </td>
                  <td className="px-4 py-2.5">
                    <Toggle label={`Enable ${m.name}`} checked={m.enabled} onChange={(next) => void toggle(m, next)} />
                  </td>
                </tr>
              ))}
              {models.length === 0 && (
                <tr>
                  <td colSpan={10} className="px-4 py-8 text-center text-white/45">
                    No models match.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>
      <p className="text-xs text-white/40">
        Quality is the routing profile (0–1); speed and first-token time are live measurements, falling back to the profile until a model has traffic.
        Disabled models are never routed to.
      </p>
    </div>
  );
}
