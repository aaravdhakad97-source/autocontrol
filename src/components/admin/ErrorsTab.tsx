"use client";
import { RotateCcw, X } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { cn, formatMs, timeAgo } from "@/lib/format";
import { CandidateTable } from "./RoutingTab";
import type { ErrorsResponse, ReplayResult } from "./types";
import { adminAction, Badge, Btn, ErrorNote, Panel, RefreshButton, usd, useAdminResource } from "./ui";

const EVENT_TONE: Record<string, "rose" | "amber" | "cyan" | "plain"> = {
  down: "rose",
  key_invalid: "amber",
  key_rate_limited: "amber",
  recovered: "cyan",
};

export function ErrorsTab() {
  const { data, error, loading, reload } = useAdminResource<ErrorsResponse>("/admin/errors", 30_000);
  const [replay, setReplay] = useState<ReplayResult | null>(null);
  const [replaying, setReplaying] = useState<string | null>(null);

  async function runReplay(taskId: string) {
    setReplaying(taskId);
    const res = await adminAction(() => api<ReplayResult>(`/admin/replay/${taskId}`, { method: "POST" }));
    setReplaying(null);
    if (res) setReplay(res);
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Errors</h1>
        <span className="text-sm text-white/45">Provider errors are stored sanitised: no keys, no raw provider responses.</span>
        <span className="ml-auto" />
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <ErrorNote message={error} />
      {!data && !error && <div className="skeleton h-64 rounded-xl" />}

      {replay && (
        <Panel
          title="Replay: routing then vs. now"
          description="Classification and ranking re-run with today's weights and health. Nothing is executed or charged."
          actions={
            <button onClick={() => setReplay(null)} className="rounded-full p-1.5 text-white/50 hover:text-white" aria-label="Close replay">
              <X className="size-4" />
            </button>
          }
          className="border-accent/25"
        >
          <p className="max-h-32 overflow-auto whitespace-pre-wrap rounded-xl bg-ink-950/60 p-3 text-sm text-white/70">{replay.prompt}</p>
          <p className="mt-2 text-xs text-white/40">
            Task {replay.task.id} · {replay.task.status} · {replay.task.strategy ?? "–"} · charged {replay.task.credits_charged} credits · cost {usd(replay.task.cost_usd)}
            {replay.task.error ? ` · error: ${replay.task.error}` : ""}
          </p>
          <div className="mt-4 grid gap-5 lg:grid-cols-2">
            <div>
              <h3 className="text-sm font-medium text-white/80">Then</h3>
              {replay.original ? (
                <>
                  <p className="mt-1 text-sm text-white/55">
                    {replay.original.intent} · {replay.original.difficulty} → {replay.original.chosen_model ?? "no answer"}
                  </p>
                  {replay.original.reason && <p className="text-xs text-white/40">{replay.original.reason}</p>}
                  <CandidateTable candidates={(replay.original.candidates ?? []).slice(0, 6)} chosenId={replay.original.chosen_model} />
                </>
              ) : (
                <p className="mt-1 text-sm text-white/45">No routing record (the request failed before routing).</p>
              )}
            </div>
            <div>
              <h3 className="text-sm font-medium text-white/80">Now</h3>
              <p className="mt-1 text-sm text-white/55">
                {replay.now.classification.label} · {replay.now.classification.difficulty} · {Math.round(replay.now.classification.confidence * 100)}% sure
              </p>
              <CandidateTable candidates={replay.now.candidates} chosenId={replay.now.candidates[0]?.id} />
            </div>
          </div>
        </Panel>
      )}

      {data && (
        <div className={cn("space-y-5 transition-opacity", loading && "opacity-70")}>
          <Panel title="Failed requests" description="Requests that ended without an answer. Their credits were refunded.">
            {data.failed_tasks.length === 0 ? (
              <p className="text-sm text-white/45">None. Every request finished.</p>
            ) : (
              <ul className="divide-y divide-white/[0.05]">
                {data.failed_tasks.map((t) => (
                  <li key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 text-sm">
                    <span className="w-16 shrink-0 text-xs text-white/40">{timeAgo(t.started_at)}</span>
                    {t.intent && <span className="text-white/80">{t.intent}</span>}
                    {t.difficulty && <Badge>{t.difficulty}</Badge>}
                    {t.strategy && <Badge tone="violet">{t.strategy}</Badge>}
                    <span className="min-w-0 flex-1 truncate text-rose/85" title={t.error ?? ""}>
                      {t.error ?? "unknown error"}
                    </span>
                    <Btn onClick={() => void runReplay(t.id)} disabled={replaying !== null}>
                      <RotateCcw className="size-3.5" /> {replaying === t.id ? "Replaying…" : "Replay routing"}
                    </Btn>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <div className="grid gap-5 xl:grid-cols-2">
            <Panel title="Failed model calls" description="Each attempt that failed over to another model or key.">
              {data.failed_calls.length === 0 ? (
                <p className="text-sm text-white/45">No failed calls.</p>
              ) : (
                <div className="max-h-[420px] overflow-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="sticky top-0 bg-ink-900 text-xs text-white/40">
                      <tr>
                        <th className="py-2 pr-3 font-medium">When</th>
                        <th className="py-2 pr-3 font-medium">Model</th>
                        <th className="py-2 pr-3 font-medium">Error</th>
                        <th className="py-2 text-right font-medium">After</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.05]">
                      {data.failed_calls.map((c, i) => (
                        <tr key={`${c.created_at}-${i}`}>
                          <td className="py-2 pr-3 text-xs whitespace-nowrap text-white/40">{timeAgo(c.created_at)}</td>
                          <td className="py-2 pr-3 text-white/80">
                            {c.model_id}
                            {c.role && <span className="ml-1.5 text-xs text-white/35">{c.role}</span>}
                          </td>
                          <td className="py-2 pr-3 text-rose/85">{c.error_kind ?? "error"}</td>
                          <td className="py-2 text-right text-white/50 tabular-nums">{c.latency_ms != null ? formatMs(c.latency_ms) : "–"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>

            <Panel title="Provider events" description="Outages, recoveries and rejected keys. Alerts go to Discord/Telegram when configured.">
              {data.health_events.length === 0 ? (
                <p className="text-sm text-white/45">No events.</p>
              ) : (
                <ul className="max-h-[420px] divide-y divide-white/[0.05] overflow-auto">
                  {data.health_events.map((e, i) => (
                    <li key={`${e.created_at}-${i}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
                      <span className="w-16 shrink-0 text-xs text-white/40">{timeAgo(e.created_at)}</span>
                      <span className="text-white/80">{e.provider_id}</span>
                      <Badge tone={EVENT_TONE[e.kind] ?? "plain"}>{e.kind.replace(/_/g, " ")}</Badge>
                      {e.message && <span className="w-full truncate pl-[4.75rem] text-xs text-white/45" title={e.message}>{e.message}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
        </div>
      )}
    </div>
  );
}
