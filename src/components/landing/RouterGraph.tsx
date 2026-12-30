"use client";
/**
 * "Watch the router decide": calls the real router (GET /engine/route-preview) — classify
 * and rank without running anything — and shows what it understood and how the models ranked.
 */
import { useInView } from "framer-motion";
import { Loader2, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn, pct } from "@/lib/format";
import type { RoutePreview } from "@/lib/types";
import { SectionHeading } from "../fx/Reveal";

const EXAMPLES = [
  "Build a portfolio website for a wedding photographer",
  "Why does my React useEffect run twice in development?",
  "Summarize the key ideas of stoicism in 5 bullets",
  "Analyze monthly sales data and find the strongest trend",
  "Draw a neon fox walking through a rainy city at night",
  "Translate 'see you tomorrow' into Japanese and Spanish",
];

function truncate(text: string, max: number) {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

export function RouterGraph() {
  const sectionRef = useRef<HTMLDivElement>(null);
  const inView = useInView(sectionRef, { margin: "-100px" });
  const [query, setQuery] = useState(EXAMPLES[0]);
  const [auto, setAuto] = useState(true);
  const index = useRef(0);
  const [data, setData] = useState<RoutePreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Fetch (debounced) whenever the query changes.
  useEffect(() => {
    if (!inView && !data) return;
    const q = query.trim();
    if (!q) return;
    let alive = true;
    const id = window.setTimeout(async () => {
      setLoading(true);
      try {
        const res = await api<RoutePreview>(`/engine/route-preview?q=${encodeURIComponent(q.slice(0, 2000))}`);
        if (alive) {
          setData(res);
          setError(null);
        }
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : "The router isn't reachable right now.");
      } finally {
        if (alive) setLoading(false);
      }
    }, auto ? 0 : 450);
    return () => {
      alive = false;
      window.clearTimeout(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, inView]);

  // Cycle through examples until the visitor types their own.
  useEffect(() => {
    if (!auto || !inView) return;
    const id = window.setInterval(() => {
      index.current = (index.current + 1) % EXAMPLES.length;
      setQuery(EXAMPLES[index.current]);
    }, 5200);
    return () => window.clearInterval(id);
  }, [auto, inView]);

  const candidates = data?.candidates.slice(0, 5) ?? [];
  const picked = data?.picked;

  return (
    <section id="router" className="relative scroll-mt-24 py-20 sm:py-28" ref={sectionRef}>
      <div className="mx-auto max-w-6xl px-5">
        <SectionHeading
          eyebrow="The router, live"
          title="Watch it pick the best model"
          sub="This is the real router on our server, scoring the models connected right now. Type anything: nothing is run or charged, it only shows the decision."
        />

        <div className="mt-10 rounded-xl border border-white/10 bg-ink-850 p-4 sm:p-6">
          <div className="flex items-center gap-2 rounded-xl bg-white/[0.04] px-4 py-2.5 ring-1 ring-white/10 focus-within:ring-accent/50">
            <Search className="size-4 shrink-0 text-white/40" />
            <label htmlFor="router-q" className="sr-only">
              Type a request to see how it would be routed
            </label>
            <input
              id="router-q"
              value={query}
              maxLength={2000}
              onChange={(e) => {
                setAuto(false);
                setQuery(e.target.value);
              }}
              className="min-w-0 flex-1 bg-transparent text-[0.95rem] text-white placeholder:text-white/35 focus:outline-none"
              placeholder="Type a request…"
            />
            {loading && <Loader2 className="size-4 animate-spin text-accent" />}
          </div>
          <div className="scrollbar-thin -mx-1 mt-3 flex gap-1.5 overflow-x-auto px-1 pb-1 sm:flex-wrap sm:overflow-visible">
            {EXAMPLES.map((ex, i) => (
              <button
                key={ex}
                onClick={() => {
                  setAuto(false);
                  index.current = i;
                  setQuery(ex);
                }}
                className={cn(
                  "shrink-0 whitespace-nowrap rounded-md border px-2.5 py-1 text-xs transition",
                  query === ex ? "border-accent/50 bg-accent/10 text-white" : "border-white/10 text-white/55 hover:text-white",
                )}
              >
                {truncate(ex, 34)}
              </button>
            ))}
          </div>

          {error && !data && <p className="mt-6 text-center text-sm text-white/50">{error}</p>}

          {data && (
            <>
              <div className="mt-6 grid gap-x-10 gap-y-6 md:grid-cols-[13rem_minmax(0,1fr)]">
                <dl className="grid grid-cols-3 gap-4 text-sm md:block md:space-y-4">
                  <div>
                    <dt className="text-white/50">Kind of job</dt>
                    <dd className="mt-0.5 font-medium text-white">{data.classification.label}</dd>
                  </div>
                  <div>
                    <dt className="text-white/50">How hard</dt>
                    <dd className="mt-0.5 font-medium text-white capitalize">{data.classification.difficulty}</dd>
                  </div>
                  <div>
                    <dt className="text-white/50">Decided in</dt>
                    <dd className="mt-0.5 font-medium text-white tabular-nums">{data.routing_ms < 1 ? "under 1" : Math.round(data.routing_ms)} ms</dd>
                  </div>
                </dl>
                <ol aria-label="Best models for this request, in order">
                  {candidates.map((c, i) => {
                    const chosen = picked?.id === c.id;
                    return (
                      <li
                        key={c.id}
                        className={cn(
                          "grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-center gap-3 border-b border-white/[0.08] px-3 py-2.5 last:border-b-0",
                          chosen && "rounded-lg border-b-transparent bg-accent/10",
                        )}
                      >
                        <span className={cn("text-sm tabular-nums", chosen ? "font-medium text-accent" : "text-white/45")}>{i + 1}</span>
                        <span className="min-w-0">
                          <span className={cn("block truncate", chosen ? "font-medium text-white" : "text-white/80")}>{c.name}</span>
                          <span className="block truncate text-xs text-white/50">
                            {c.provider}
                            {c.is_mock ? " · simulated" : ""}
                          </span>
                        </span>
                        <span className="flex items-center gap-3">
                          <span className="hidden h-1.5 w-24 overflow-hidden rounded-full bg-white/10 sm:block lg:w-36" aria-hidden>
                            <span
                              className={cn("block h-full rounded-full transition-[width] duration-500 ease-out", chosen ? "bg-accent" : "bg-white/35")}
                              style={{ width: pct(Math.max(0.04, Math.min(1, c.score))) }}
                            />
                          </span>
                          <span className={cn("w-8 text-right text-sm tabular-nums", chosen ? "font-medium text-white" : "text-white/60")}>{Math.round(c.score * 100)}</span>
                        </span>
                      </li>
                    );
                  })}
                </ol>
              </div>
              {picked && (
                <p className="mt-5 border-t border-white/[0.08] pt-4 text-sm leading-relaxed text-white/70">
                  <strong className="font-medium text-white">{picked.name}</strong> gets it: {picked.reason ?? `best for ${data.classification.label.toLowerCase()}`}.
                </p>
              )}
              {data.mock_mode && <p className="mt-2 text-center text-xs text-amber/70">Showing simulated models. Connect a provider key to see real ones here.</p>}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
