"use client";
import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { cn, formatMs, pct } from "@/lib/format";
import { useWhileVisible } from "@/lib/useWhileVisible";

interface ProviderStatus {
  id: string;
  name: string;
  status: string;
  success_rate: number;
  latency_ms: number | null;
  simulated: boolean;
  local: boolean;
  models: number;
}

interface StatusResponse {
  overall: "operational" | "degraded" | "major_outage" | "no_providers";
  providers: ProviderStatus[];
  mock_mode: boolean;
  checked_at: number;
}

const OVERALL = {
  operational: { label: "All systems operational", tone: "text-mint", dot: "bg-mint" },
  degraded: { label: "Some providers are degraded — requests fail over automatically", tone: "text-amber", dot: "bg-amber" },
  major_outage: { label: "Major outage", tone: "text-rose", dot: "bg-rose" },
  no_providers: { label: "No providers connected yet", tone: "text-white/60", dot: "bg-white/40" },
} as const;

function dot(status: string) {
  return status === "operational" ? "bg-mint" : status === "degraded" || status === "recovering" ? "bg-amber" : status === "disabled" ? "bg-white/30" : "bg-rose";
}

export function StatusBoard() {
  const [data, setData] = useState<StatusResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api<StatusResponse>("/engine/status"));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Status unavailable.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);
  useWhileVisible(() => void load(), 30_000);

  const overall = data ? OVERALL[data.overall] : null;
  return (
    <div>
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="font-mono text-xs uppercase tracking-[0.22em] text-accent">Status</p>
          <h1 className="mt-3 font-display text-4xl font-semibold text-white">System status</h1>
          <p className="mt-2 text-white/55">Live health of every connected model provider, from the engine&apos;s own checks. Refreshes every 30 seconds.</p>
        </div>
        <button onClick={() => void load()} className="rounded-full border border-white/10 p-2.5 text-white/60 hover:text-white" aria-label="Refresh">
          <RefreshCw className={cn("size-4", loading && "animate-spin")} />
        </button>
      </div>

      {error && <p className="mt-8 rounded-xl border border-rose/30 bg-rose/10 p-4 text-rose">{error}</p>}

      {data && overall && (
        <>
          <div className="mt-8 flex items-center gap-3 rounded-xl border border-white/[0.08] bg-white/[0.02] p-5">
            <span className="relative flex size-3">
              <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-60", overall.dot)} />
              <span className={cn("relative inline-flex size-3 rounded-full", overall.dot)} />
            </span>
            <p className={cn("font-medium", overall.tone)}>{overall.label}</p>
            <span className="ml-auto text-xs text-white/35">checked {new Date(data.checked_at * 1000).toLocaleTimeString()}</span>
          </div>
          {data.mock_mode && (
            <p className="mt-3 text-sm text-amber/80">Running on built-in simulators: no real provider API keys are connected yet.</p>
          )}
          <div className="mt-6 divide-y divide-white/[0.06] rounded-xl border border-white/[0.08]">
            {data.providers.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center gap-x-6 gap-y-1 px-5 py-4">
                <span className={cn("size-2.5 rounded-full", dot(p.status))} />
                <span className="min-w-[160px] font-medium text-white">
                  {p.name}
                  {p.simulated && <span className="ml-2 text-xs text-white/35">simulator</span>}
                  {p.local && <span className="ml-2 text-xs text-white/35">local</span>}
                </span>
                <span className="text-sm text-white/50 capitalize">{p.status}</span>
                <span className="text-sm text-white/50">{p.models} models</span>
                <span className="text-sm text-white/50">{pct(p.success_rate)} success</span>
                <span className="text-sm text-white/50">{p.latency_ms ? `${formatMs(p.latency_ms)} avg` : "no traffic yet"}</span>
              </div>
            ))}
            {data.providers.length === 0 && <p className="px-5 py-6 text-white/50">No providers are connected.</p>}
          </div>
        </>
      )}
    </div>
  );
}
