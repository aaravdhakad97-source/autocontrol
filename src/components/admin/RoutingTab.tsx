"use client";
import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { cn, formatMs, timeAgo } from "@/lib/format";
import type { Candidate, RoutePreview } from "@/lib/types";
import type { RoutingEntry, Weights } from "./types";
import { adminAction, Badge, Btn, errorText, ErrorNote, inputClass, Panel, RefreshButton, useAdminResource } from "./ui";

const FACTORS: { key: keyof Weights; label: string; hint: string }[] = [
  { key: "quality", label: "Quality", hint: "How good the model is for this kind of task and difficulty" },
  { key: "reliability", label: "Reliability", hint: "Live success rate of the provider and model" },
  { key: "speed", label: "Speed", hint: "Tokens per second and time to first token" },
  { key: "cost", label: "Cost", hint: "Cheaper models score higher" },
];

export function RoutingTab() {
  return (
    <div className="space-y-5">
      <h1 className="font-display text-xl font-semibold text-white">Routing</h1>
      <div className="grid gap-5 xl:grid-cols-2">
        <WeightsEditor />
        <RoutePreviewPanel />
      </div>
      <RoutingLog />
    </div>
  );
}

function WeightsEditor() {
  const { data, error, reload } = useAdminResource<{ weights: Weights; defaults: Weights }>("/admin/weights");
  const [draft, setDraft] = useState<Weights | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (data) setDraft(data.weights);
  }, [data]);

  if (!data || !draft) return error ? <ErrorNote message={error} /> : <div className="skeleton h-72 rounded-xl" />;
  const total = FACTORS.reduce((sum, f) => sum + draft[f.key], 0);
  const changed = FACTORS.some((f) => Math.abs(draft[f.key] - data.weights[f.key]) > 1e-9);

  async function save() {
    if (!draft || total <= 0) return;
    setSaving(true);
    const res = await adminAction(() => api<{ weights: Weights }>("/admin/weights", { method: "PUT", json: draft }), "Routing weights saved. New requests use them now.");
    setSaving(false);
    if (res) void reload();
  }

  return (
    <Panel
      title="Score weights"
      description="score = Σ factor × weight. Weights are normalised, so only their proportions matter."
      actions={
        <>
          <Btn onClick={() => setDraft(data.defaults)} disabled={saving}>
            Defaults
          </Btn>
          <Btn tone="primary" onClick={() => void save()} disabled={!changed || saving || total <= 0}>
            {saving ? "Saving…" : "Save"}
          </Btn>
        </>
      }
    >
      <div className="space-y-4">
        {FACTORS.map((f) => {
          const share = total > 0 ? draft[f.key] / total : 0;
          return (
            <div key={f.key}>
              <div className="flex items-baseline justify-between gap-3 text-sm">
                <label htmlFor={`w-${f.key}`} className="text-white/85">
                  {f.label}
                </label>
                <span className="tabular-nums text-white/55">
                  {draft[f.key].toFixed(2)} <span className="text-white/35">· {(share * 100).toFixed(0)}%</span>
                </span>
              </div>
              <input
                id={`w-${f.key}`}
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={draft[f.key]}
                onChange={(e) => setDraft({ ...draft, [f.key]: Number(e.target.value) })}
                className="mt-1 w-full accent-accent"
              />
              <p className="text-xs text-white/40">{f.hint}</p>
            </div>
          );
        })}
      </div>
      {total <= 0 && <p className="mt-3 text-sm text-rose">At least one weight must be above zero.</p>}
      <p className="mt-4 text-xs text-white/40">
        Free users only ever see the efficient tier, whatever the weights. Team roles (coder, reviewer…) apply their own adjustments on top.
      </p>
    </Panel>
  );
}

function RoutePreviewPanel() {
  const [prompt, setPrompt] = useState("Build a landing page for a coffee shop with a menu and contact form");
  const [result, setResult] = useState<RoutePreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function preview(e?: React.FormEvent) {
    e?.preventDefault();
    if (!prompt.trim()) return;
    setBusy(true);
    try {
      setResult(await api<RoutePreview>(`/engine/route-preview?q=${encodeURIComponent(prompt.trim())}`));
      setError(null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Try a prompt" description="Classify and rank with the saved weights. Nothing runs and nothing is charged.">
      <form onSubmit={preview} className="flex gap-2">
        <input value={prompt} onChange={(e) => setPrompt(e.target.value)} aria-label="Prompt to route" maxLength={2000} className={cn(inputClass, "min-w-0 flex-1")} />
        <Btn type="submit" tone="primary" disabled={busy || !prompt.trim()}>
          {busy ? "Routing…" : "Route"}
        </Btn>
      </form>
      <ErrorNote message={error} />
      {result && (
        <div className="mt-4">
          <div className="flex flex-wrap gap-1.5 text-xs">
            <Badge tone="cyan">{result.classification.label}</Badge>
            <Badge>{result.classification.difficulty}</Badge>
            <Badge>{Math.round(result.classification.confidence * 100)}% sure · {result.classification.method}</Badge>
            <Badge tone="violet">{result.strategy_label}</Badge>
            <Badge>{formatMs(result.routing_ms)}</Badge>
          </div>
          <CandidateTable candidates={result.candidates.slice(0, 6)} chosenId={result.picked?.id} />
        </div>
      )}
    </Panel>
  );
}

export function CandidateTable({ candidates, chosenId }: { candidates: Candidate[]; chosenId?: string | null }) {
  if (!candidates.length) return <p className="mt-3 text-sm text-white/45">No eligible models.</p>;
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[520px] text-left text-sm tabular-nums">
        <thead className="text-xs text-white/40">
          <tr>
            <th className="py-1.5 pr-3 font-medium">Model</th>
            <th className="py-1.5 pr-3 text-right font-medium">Score</th>
            <th className="py-1.5 pr-3 text-right font-medium">Quality</th>
            <th className="py-1.5 pr-3 text-right font-medium">Reliab.</th>
            <th className="py-1.5 pr-3 text-right font-medium">Speed</th>
            <th className="py-1.5 text-right font-medium">Cost</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/[0.05]">
          {candidates.map((c) => (
            <tr key={c.id} className={cn(c.id === chosenId ? "text-white" : "text-white/60")}>
              <td className="py-1.5 pr-3">
                {c.id === chosenId && <span className="mr-1.5 text-accent">→</span>}
                {c.name}
                <span className="ml-1.5 text-xs text-white/35">{c.provider}</span>
              </td>
              <td className="py-1.5 pr-3 text-right font-medium">{c.score.toFixed(3)}</td>
              <td className="py-1.5 pr-3 text-right">{c.parts?.quality?.toFixed(2) ?? "–"}</td>
              <td className="py-1.5 pr-3 text-right">{c.parts?.reliability?.toFixed(2) ?? "–"}</td>
              <td className="py-1.5 pr-3 text-right">{c.parts?.speed?.toFixed(2) ?? "–"}</td>
              <td className="py-1.5 text-right">{c.parts?.cost?.toFixed(2) ?? "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RoutingLog() {
  const { data, error, loading, reload } = useAdminResource<{ entries: RoutingEntry[] }>("/admin/routing", 30_000);
  const [open, setOpen] = useState<string | null>(null);

  return (
    <Panel title="Routing log" description="The latest decisions, with every candidate's score." actions={<RefreshButton loading={loading} onClick={() => void reload()} />}>
      <ErrorNote message={error} />
      {!data && !error && <div className="skeleton h-40 rounded-xl" />}
      {data && data.entries.length === 0 && <p className="text-sm text-white/45">No requests routed yet.</p>}
      {data && data.entries.length > 0 && (
        <ul className={cn("divide-y divide-white/[0.05] transition-opacity", loading && "opacity-70")}>
          {data.entries.map((e) => {
            const chosen = (e.candidates ?? []).find((c) => c.id === e.chosen_model);
            return (
            <li key={e.id}>
              <button
                onClick={() => setOpen(open === e.id ? null : e.id)}
                aria-expanded={open === e.id}
                className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 py-2.5 text-left text-sm hover:bg-white/[0.02]"
              >
                <span className="w-16 shrink-0 text-xs text-white/40">{timeAgo(e.created_at)}</span>
                <span className="text-white/85">{e.intent}</span>
                <Badge>{e.difficulty}</Badge>
                <Badge tone="violet">{e.strategy}</Badge>
                <span className="text-white/45">→</span>
                <span className="font-medium text-white">{chosen?.name ?? e.chosen_model ?? "no answer"}</span>
                <span className="ml-auto text-xs text-white/40 tabular-nums">{e.routing_ms != null ? formatMs(e.routing_ms) : ""}</span>
                <ChevronDown className={cn("size-4 text-white/35 transition", open === e.id && "rotate-180")} />
              </button>
              {open === e.id && (
                <div className="pb-4 pl-0 sm:pl-[4.75rem]">
                  {e.reason && <p className="text-sm text-white/60">Why: {e.reason}</p>}
                  <p className="mt-1 text-xs text-white/40">
                    {Math.round(e.confidence * 100)}% confident · classified by {e.method}
                    {e.task_id ? ` · task ${e.task_id}` : ""}
                  </p>
                  <CandidateTable candidates={(e.candidates ?? []).slice(0, 6)} chosenId={e.chosen_model} />
                </div>
              )}
            </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
