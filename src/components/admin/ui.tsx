"use client";
import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { cn, timeAgo } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { HealthStatus } from "./types";

/** Loads an admin endpoint; keeps the previous data on screen while it refetches. */
export function useAdminResource<T>(path: string, refreshMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const request = useRef(0);

  const reload = useCallback(async () => {
    const id = ++request.current;
    setLoading(true);
    try {
      const result = await api<T>(path);
      if (id === request.current) {
        setData(result);
        setError(null);
      }
    } catch (err) {
      if (id === request.current) setError(errorText(err));
    } finally {
      if (id === request.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    void reload();
    if (!refreshMs) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void reload();
    }, refreshMs);
    return () => window.clearInterval(timer);
  }, [reload, refreshMs]);

  return { data, setData, error, loading, reload };
}

export function errorText(err: unknown): string {
  return err instanceof ApiError || err instanceof Error ? err.message : "Something went wrong.";
}

/** Run an admin action with a toast on failure (and optionally on success). */
export async function adminAction<T>(task: () => Promise<T>, success?: string): Promise<T | undefined> {
  try {
    const result = await task();
    if (success) toast(success, "success");
    return result;
  } catch (err) {
    toast(errorText(err), "error");
    return undefined;
  }
}

export function usd(value: number | null | undefined): string {
  const v = value ?? 0;
  if (v === 0) return "$0";
  const digits = Math.abs(v) < 0.1 ? 4 : 2;
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
}

export function compact(value: number): string {
  return new Intl.NumberFormat("en-US", { notation: value >= 10_000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(value);
}

export function agoUnix(seconds: number | null | undefined): string {
  return seconds ? timeAgo(new Date(seconds * 1000).toISOString()) : "never";
}

export function Panel({ title, description, actions, children, className }: { title?: string; description?: string; actions?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-xl border border-white/[0.08] bg-ink-900 p-4 sm:p-5", className)}>
      {(title || actions) && (
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-base font-semibold text-white">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-white/50">{description}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

/** Stat tile: label · value · optional detail line. Values use proportional figures in the UI sans. */
export function StatTile({ label, value, detail, tone }: { label: string; value: string; detail?: React.ReactNode; tone?: "warn" | "bad" }) {
  return (
    <div className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
      <p className="text-sm text-white/55">{label}</p>
      <p className={cn("mt-1 font-sans text-2xl font-semibold text-white", tone === "warn" && "text-amber", tone === "bad" && "text-rose")}>{value}</p>
      {detail && <p className="mt-1 text-xs text-white/45">{detail}</p>}
    </div>
  );
}

const STATUS: Record<HealthStatus, { label: string; dot: string; text: string; icon: string }> = {
  operational: { label: "Operational", dot: "bg-mint", text: "text-mint", icon: "●" },
  degraded: { label: "Degraded", dot: "bg-amber", text: "text-amber", icon: "▲" },
  down: { label: "Down", dot: "bg-rose", text: "text-rose", icon: "■" },
  disabled: { label: "Disabled", dot: "bg-white/30", text: "text-white/50", icon: "○" },
};

/** Status always pairs color with a shape and a word, never color alone. */
export function StatusPill({ status }: { status: HealthStatus }) {
  const s = STATUS[status] ?? STATUS.down;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-md border border-white/10 px-2.5 py-0.5 text-xs font-medium", s.text)}>
      <span aria-hidden className="text-[0.65rem] leading-none">
        {s.icon}
      </span>
      {s.label}
    </span>
  );
}

export function Badge({ children, tone = "plain" }: { children: React.ReactNode; tone?: "plain" | "cyan" | "violet" | "amber" | "rose" }) {
  const tones = {
    plain: "border-white/10 text-white/55",
    cyan: "border-accent/30 text-accent",
    violet: "border-accent/40 text-accent",
    amber: "border-amber/30 text-amber",
    rose: "border-rose/30 text-rose",
  };
  return <span className={cn("inline-flex items-center rounded-md border px-2 py-0.5 text-[0.7rem] font-medium", tones[tone])}>{children}</span>;
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (next: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative h-6 w-10 shrink-0 rounded-full border transition disabled:opacity-40",
        checked ? "border-accent/50 bg-accent/30" : "border-white/15 bg-white/[0.06]",
      )}
    >
      <span className={cn("absolute top-0.5 size-[1.125rem] rounded-full bg-white transition-all", checked ? "left-[1.05rem]" : "left-0.5")} />
    </button>
  );
}

export function Btn({
  children,
  onClick,
  disabled,
  tone = "plain",
  type = "button",
  title,
}: {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  tone?: "plain" | "primary" | "danger";
  type?: "button" | "submit";
  title?: string;
}) {
  return (
    <button
      type={type}
      title={title}
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm transition disabled:opacity-40",
        tone === "primary" && "bg-brand font-medium text-ink-950",
        tone === "plain" && "border border-white/12 text-white/75 hover:border-white/25 hover:text-white",
        tone === "danger" && "border border-rose/30 text-rose hover:bg-rose/10",
      )}
    >
      {children}
    </button>
  );
}

export function RefreshButton({ loading, onClick }: { loading: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} className="rounded-full border border-white/10 p-2 text-white/60 hover:text-white" aria-label="Refresh">
      <RefreshCw className={cn("size-4", loading && "animate-spin")} />
    </button>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <p className="rounded-xl border border-rose/30 bg-rose/10 px-4 py-3 text-sm text-rose">{message}</p>;
}

export const inputClass =
  "rounded-xl border border-white/10 bg-ink-950/70 px-3 py-2 text-sm text-white placeholder:text-white/30 outline-none focus:border-accent/50";
