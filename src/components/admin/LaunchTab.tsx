"use client";
import { CheckCircle2, ChevronDown, CircleDashed, ExternalLink, Loader2, XCircle } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { cn, timeAgo } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { LaunchActionResult, LaunchCheck, LaunchItem, LaunchResponse } from "./types";
import { adminAction, ErrorNote, RefreshButton, usd, useAdminResource } from "./ui";

export function LaunchTab() {
  const { data, setData, error, loading, reload } = useAdminResource<LaunchResponse>("/admin/launch");
  const [busy, setBusy] = useState<string | null>(null);

  if (!data) {
    return error ? (
      <ErrorNote message={error} />
    ) : (
      <div className="space-y-3" aria-busy="true">
        <div className="skeleton h-24 rounded-xl" />
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} className="skeleton h-20 rounded-xl" />
        ))}
      </div>
    );
  }

  async function runAction(item: LaunchItem, actionId: string) {
    setBusy(`${item.id}:${actionId}`);
    const result = await adminAction(() => api<LaunchActionResult>(`/admin/launch/${actionId}`, { method: "POST" }));
    setBusy(null);
    if (!result) return;
    setData(result.status);
    toast(result.message, result.ok ? "success" : "error", result.ok ? 4200 : 8000);
  }

  async function setTick(item: LaunchItem, done: boolean) {
    setBusy(`${item.id}:tick`);
    const status = await adminAction(() => api<LaunchResponse>(`/admin/launch/${item.id}`, { method: "PUT", json: { done } }));
    setBusy(null);
    if (status) setData(status);
  }

  const share = Math.round((data.done / Math.max(1, data.total)) * 100);
  return (
    <div className={cn("space-y-5 transition-opacity", loading && "opacity-70")}>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Launch readiness</h1>
        <span className="text-sm text-white/55">
          {data.done} of {data.total} ready
        </span>
        <span className="ml-auto" />
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <ErrorNote message={error} />

      <section
        className={cn(
          "rounded-xl border p-4 sm:p-5",
          data.ready ? "border-mint/30 bg-mint/[0.06]" : "border-amber/30 bg-amber/[0.05]",
        )}
      >
        <p className={cn("font-medium", data.ready ? "text-mint" : "text-amber")}>
          {data.ready ? "Every item is ready. You can share the link." : "Don't share a public link until every item is ready."}
        </p>
        <p className="mt-1 text-sm text-white/60">
          Each item blocks one way of losing money or users. The engine checks what it can by itself; a step only you can
          do needs your tick.
        </p>
        <div
          className="mt-4 h-2 overflow-hidden rounded-full bg-white/[0.08]"
          role="progressbar"
          aria-label="Launch items ready"
          aria-valuemin={0}
          aria-valuemax={data.total}
          aria-valuenow={data.done}
        >
          <div className={cn("h-full rounded-full transition-all", data.ready ? "bg-mint" : "bg-accent")} style={{ width: `${share}%` }} />
        </div>
        <SpendLine spend={data.spend} />
      </section>

      <ol className="space-y-3">
        {data.items.map((item, index) => (
          <ItemCard key={item.id} item={item} index={index + 1} busy={busy} onAction={runAction} onTick={setTick} />
        ))}
      </ol>
    </div>
  );
}

function SpendLine({ spend }: { spend: LaunchResponse["spend"] }) {
  const parts = [
    `Provider spend today ${usd(spend.day_usd)}${spend.day_cap_usd > 0 ? ` of ${usd(spend.day_cap_usd)}` : ""}`,
    `this month ${usd(spend.month_usd)}${spend.month_cap_usd > 0 ? ` of ${usd(spend.month_cap_usd)}` : ""}`,
  ];
  return (
    <p className={cn("mt-3 text-xs", spend.blocked ? "text-rose" : "text-white/45")}>
      {parts.join(" · ")}
      {spend.blocked && " · cap reached: paid models are paused"}
    </p>
  );
}

function ItemCard({
  item,
  index,
  busy,
  onAction,
  onTick,
}: {
  item: LaunchItem;
  index: number;
  busy: string | null;
  onAction: (item: LaunchItem, actionId: string) => void;
  onTick: (item: LaunchItem, done: boolean) => void;
}) {
  const [open, setOpen] = useState(!item.done);
  const panelId = `launch-${item.id}`;
  return (
    <li className={cn("rounded-xl border bg-ink-900", item.done ? "border-white/[0.08]" : "border-amber/25")}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls={panelId}
        className="flex w-full items-center gap-3 p-4 text-left sm:px-5"
      >
        <span className="w-5 shrink-0 text-right text-sm tabular-nums text-white/35">{index}</span>
        <span className="min-w-0 flex-1">
          <span className="block font-medium text-white">{item.title}</span>
          <span className="block text-sm text-white/50">{item.why}</span>
        </span>
        <ReadyPill done={item.done} />
        <ChevronDown className={cn("size-4 shrink-0 text-white/40 transition-transform", open && "rotate-180")} aria-hidden />
      </button>

      {open && (
        <div id={panelId} className="space-y-4 border-t border-white/[0.06] px-4 pb-4 pt-3 sm:px-5 sm:pl-[3.25rem]">
          {item.checks.length > 0 && (
            <ul className="space-y-2">
              {item.checks.map((c) => (
                <CheckLine key={c.label} check={c} />
              ))}
            </ul>
          )}

          {item.report && item.report.length > 0 && (
            <ul className="space-y-1 rounded-xl border border-white/[0.06] bg-ink-950/50 p-3 text-sm" aria-label="Last drill steps">
              {item.report.map((step) => (
                <li key={step.label} className="flex items-start gap-2">
                  <span aria-hidden className={cn("mt-0.5 text-xs", step.ok ? "text-mint" : "text-rose")}>
                    {step.ok ? "✓" : "✕"}
                  </span>
                  <span className={step.ok ? "text-white/65" : "text-rose"}>
                    {step.label}
                    <span className="sr-only">{step.ok ? " (passed)" : " (failed)"}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}

          {item.manual && (
            <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-3">
              <p className="text-xs font-medium uppercase tracking-wider text-white/45">Your step</p>
              <p className="mt-1 text-sm text-white/75">{item.manual}</p>
              <label className="mt-3 flex items-center gap-2 text-sm text-white/80">
                <input
                  type="checkbox"
                  className="size-4 accent-accent"
                  checked={item.ticked}
                  disabled={busy === `${item.id}:tick`}
                  onChange={(e) => onTick(item, e.target.checked)}
                />
                I&apos;ve done this
                {item.ticked && item.ticked_at && (
                  <span className="text-xs text-white/40">
                    · {item.ticked_by ? `${item.ticked_by}, ` : ""}
                    {timeAgo(item.ticked_at)}
                  </span>
                )}
              </label>
            </div>
          )}

          {(item.actions.length > 0 || item.links.length > 0) && (
            <div className="flex flex-wrap items-center gap-2">
              {item.actions.map((a) => {
                const running = busy === `${item.id}:${a.id}`;
                return (
                  <button
                    key={a.id}
                    type="button"
                    disabled={busy !== null}
                    onClick={() => onAction(item, a.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-accent/30 px-3.5 py-1.5 text-sm text-accent transition hover:bg-accent/10 disabled:opacity-40"
                  >
                    {running && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
                    {a.label}
                  </button>
                );
              })}
              {item.links.map((l) => (
                <ItemLink key={l.href + l.label} label={l.label} href={l.href} />
              ))}
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function ReadyPill({ done }: { done: boolean }) {
  return done ? (
    <span className="inline-flex shrink-0 items-center gap-1 rounded-md border border-mint/30 px-2.5 py-0.5 text-xs font-medium text-mint">
      <CheckCircle2 className="size-3.5" aria-hidden /> Ready
    </span>
  ) : (
    <span className="inline-flex shrink-0 items-center gap-1 rounded-md border border-amber/30 px-2.5 py-0.5 text-xs font-medium text-amber">
      <CircleDashed className="size-3.5" aria-hidden /> To do
    </span>
  );
}

function CheckLine({ check }: { check: LaunchCheck }) {
  const icon =
    check.ok === true ? (
      <CheckCircle2 className="size-4 text-mint" aria-hidden />
    ) : check.ok === false ? (
      <XCircle className="size-4 text-rose" aria-hidden />
    ) : (
      <CircleDashed className="size-4 text-white/40" aria-hidden />
    );
  const state = check.ok === true ? "passed" : check.ok === false ? "not passing" : "not checked yet";
  return (
    <li className="flex items-start gap-2.5">
      <span className="mt-0.5 shrink-0">{icon}</span>
      <span className="min-w-0 text-sm">
        <span className="text-white/90">{check.label}</span>
        <span className="sr-only"> ({state})</span>
        {check.at && <span className="text-xs text-white/35"> · {timeAgo(check.at)}</span>}
        {check.detail && <span className="block break-words text-white/50">{check.detail}</span>}
      </span>
    </li>
  );
}

function ItemLink({ label, href }: { label: string; href: string }) {
  if (href.startsWith("#")) {
    return (
      <a href={href} className="rounded-lg border border-white/12 px-3.5 py-1.5 text-sm text-white/75 hover:border-white/25 hover:text-white">
        {label}
      </a>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1.5 rounded-lg border border-white/12 px-3.5 py-1.5 text-sm text-white/75 hover:border-white/25 hover:text-white"
    >
      {label}
      <ExternalLink className="size-3.5" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}
