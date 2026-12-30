"use client";
/**
 * Everything that shows the engine "thinking": the robot + thought bubble with the REAL
 * current step, a mini router graph of the ranked models, the build plan, a live timer,
 * skeleton lines, and the expandable "How I decided" timeline.
 */
import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, ChevronDown, CircleDashed, Info, Loader2, Repeat2, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn, formatMs, pct, ROLE_LABEL } from "@/lib/format";
import type { Candidate, Classification, LiveState, MessageMeta, PlanStep, ScoreParts, TraceEntry } from "@/lib/types";
import { Robot, type RobotState } from "../robot/Robot";
import { useTransientState } from "../robot/hooks";

export function useElapsed(startedAt: number, running = true): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => setNow(Date.now()), 100);
    return () => window.clearInterval(id);
  }, [running]);
  return Math.max(0, now - startedAt);
}

export function useLiveRobot(live?: LiveState): { state: RobotState; nonce: number } {
  const base: RobotState = !live ? "idle" : live.stage === "error" ? "error" : live.firstTokenAt || live.images.length ? "work" : "think";
  const robot = useTransientState<RobotState>(base);
  const fallbacks = live?.fallbacks.length ?? 0;
  const { play } = robot;
  useEffect(() => {
    if (fallbacks > 0) play("switch", 1700);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fallbacks]);
  return { state: robot.state, nonce: robot.nonce };
}

function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

/** Prompt -> router -> ranked models, with the chosen edge animated. */
export function RouterMini({ candidates, selectedId, className }: { candidates: Candidate[]; selectedId?: string; className?: string }) {
  const top = candidates.slice(0, 4);
  const rows = Math.max(top.length, 1);
  const height = Math.max(64, rows * 22 + 16);
  const mid = height / 2;
  const chosen = selectedId ?? top[0]?.id;
  return (
    <svg viewBox={`0 0 330 ${height}`} className={cn("w-full max-w-[380px]", className)} role="img" aria-label="Router graph: candidate models and the one picked">
      <defs>
        <linearGradient id="router-edge" x1="0" x2="1">
          <stop offset="0" stopColor="#e9b44c" />
          <stop offset="1" stopColor="#e9b44c" />
        </linearGradient>
      </defs>
      <line x1={20} y1={mid} x2={92} y2={mid} stroke="rgba(255,255,255,0.22)" strokeDasharray="3 4" style={{ animation: "dash 1.2s linear infinite" }} />
      <circle cx={12} cy={mid} r={7} fill="#d98b6a" opacity={0.85} />
      <rect x={92} y={mid - 13} width={66} height={26} rx={13} fill="rgba(233,180,76,0.16)" stroke="rgba(233,180,76,0.6)" />
      <text x={125} y={mid + 3.8} textAnchor="middle" fontSize={10.5} fill="#e9e5ff" style={{ fontFamily: "var(--font-mono)" }}>
        router
      </text>
      {top.map((c, i) => {
        const y = 8 + i * 22 + 11;
        const picked = c.id === chosen;
        return (
          <g key={c.id}>
            <path
              d={`M158 ${mid} C 178 ${mid}, 178 ${y}, 198 ${y}`}
              stroke={picked ? "url(#router-edge)" : "rgba(255,255,255,0.12)"}
              strokeWidth={picked ? 1.8 : 1}
              fill="none"
              strokeDasharray={picked ? "4 3" : undefined}
              style={picked ? { animation: "dash 0.8s linear infinite" } : undefined}
            />
            <circle cx={202} cy={y} r={3.6} fill={picked ? "#e9b44c" : "rgba(255,255,255,0.28)"} />
            <text x={211} y={y + 3.6} fontSize={10.5} fill={picked ? "#ffffff" : "rgba(255,255,255,0.55)"}>
              {truncate(c.name, 15)}
            </text>
            <rect x={296} y={y - 3} width={30} height={6} rx={3} fill="rgba(255,255,255,0.08)" />
            <motion.rect
              x={296}
              y={y - 3}
              height={6}
              rx={3}
              fill={picked ? "url(#router-edge)" : "rgba(255,255,255,0.28)"}
              initial={{ width: 0 }}
              animate={{ width: 30 * Math.max(0.04, Math.min(1, c.score)) }}
              transition={{ duration: 0.5, delay: i * 0.06 }}
            />
          </g>
        );
      })}
    </svg>
  );
}

function StepIcon({ status }: { status?: PlanStep["status"] }) {
  if (status === "running") return <Loader2 className="size-3.5 animate-spin text-accent" />;
  if (status === "done") return <CheckCircle2 className="size-3.5 text-mint" />;
  if (status === "failed") return <XCircle className="size-3.5 text-rose" />;
  return <CircleDashed className="size-3.5 text-white/30" />;
}

export function PlanSteps({ steps }: { steps: PlanStep[] }) {
  return (
    <ol className="space-y-1.5">
      {steps.map((s) => (
        <li key={s.id} className="flex items-center gap-2 text-xs">
          <StepIcon status={s.status} />
          <span className={cn("font-medium", s.status === "running" ? "text-white" : "text-white/70")}>{s.title || ROLE_LABEL[s.role] || s.role}</span>
          {s.model && <span className="truncate text-white/40">· {s.model.name}</span>}
          {s.ms !== undefined && <span className="ml-auto font-mono text-white/35">{formatMs(s.ms)}</span>}
        </li>
      ))}
    </ol>
  );
}

function ClassChips({ c }: { c: Classification }) {
  return (
    <div className="flex flex-wrap gap-1.5 text-[11px]">
      <span className="rounded-md border border-accent/40 bg-accent/10 px-2 py-0.5 text-accent">{c.label}</span>
      <span
        className={cn(
          "rounded-md border px-2 py-0.5",
          c.difficulty === "hard" ? "border-accent/40 bg-accent/10 text-accent" : c.difficulty === "medium" ? "border-amber/40 bg-amber/10 text-amber-200" : "border-mint/40 bg-mint/10 text-emerald-200",
        )}
      >
        {c.difficulty}
      </span>
      <span className="rounded-md border border-white/10 px-2 py-0.5 text-white/50">{pct(c.confidence)} sure</span>
    </div>
  );
}

const PARTS: { key: keyof ScoreParts; label: string }[] = [
  { key: "quality", label: "Quality fit" },
  { key: "reliability", label: "Reliability" },
  { key: "speed", label: "Speed" },
  { key: "cost", label: "Cost efficiency" },
];

export function DecisionDetails({
  classification,
  candidates,
  weights,
  trace,
  fallbacks,
  notes,
  verification,
  strategyLabel,
}: {
  classification?: Partial<Classification> & { label?: string };
  candidates?: Candidate[];
  weights?: Partial<ScoreParts>;
  trace?: TraceEntry[];
  fallbacks?: { from: string; to: string; reason: string }[];
  notes?: string[];
  verification?: MessageMeta["verification"];
  strategyLabel?: string;
}) {
  return (
    <div className="space-y-4 text-xs text-white/70">
      {(classification?.label || strategyLabel) && (
        <p>
          {classification?.label && (
            <>
              Classified as <strong className="text-white">{classification.label}</strong>
              {classification.difficulty && <> ({classification.difficulty})</>}
              {classification.method && <> by {classification.method}</>}
              {classification.signals && classification.signals.length > 0 && <> from signals like “{classification.signals.slice(0, 3).join("”, “")}”</>}.{" "}
            </>
          )}
          {strategyLabel && (
            <>
              Strategy: <strong className="text-white">{strategyLabel}</strong>.
            </>
          )}
        </p>
      )}
      {candidates && candidates.length > 0 && (
        <div>
          <p className="mb-1.5 font-medium text-white/80">
            Scores{" "}
            {weights && (
              <span className="font-normal text-white/40">
                (quality×{weights.quality ?? "?"} + reliability×{weights.reliability ?? "?"} + speed×{weights.speed ?? "?"} + cost×{weights.cost ?? "?"})
              </span>
            )}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[420px] border-separate border-spacing-y-1">
              <thead>
                <tr className="text-left text-[10.5px] uppercase tracking-wider text-white/35">
                  <th className="font-medium">Model</th>
                  {PARTS.map((p) => (
                    <th key={p.key} className="font-medium">
                      {p.label}
                    </th>
                  ))}
                  <th className="text-right font-medium">Score</th>
                </tr>
              </thead>
              <tbody>
                {candidates.slice(0, 5).map((c, i) => (
                  <tr key={c.id} className={i === 0 ? "text-white" : ""}>
                    <td className="pr-3">
                      <span className="block max-w-[180px] truncate">{c.name}</span>
                      <span className="block text-[10.5px] text-white/35">{c.provider}</span>
                    </td>
                    {PARTS.map((p) => (
                      <td key={p.key} className="pr-3">
                        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-white/[0.07]">
                          <div className="h-full rounded-full bg-accent/70" style={{ width: pct(c.parts?.[p.key] ?? 0) }} />
                        </div>
                      </td>
                    ))}
                    <td className="text-right font-mono">{c.score.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {candidates[0]?.reason && <p className="mt-1 text-white/50">Top pick: {candidates[0].reason}.</p>}
        </div>
      )}
      {fallbacks && fallbacks.length > 0 && (
        <div className="space-y-1">
          {fallbacks.map((f, i) => (
            <p key={i} className="flex items-start gap-1.5 text-amber/90">
              <Repeat2 className="mt-0.5 size-3.5 shrink-0" />
              <span>
                <strong>{f.to}</strong> took over from {f.from}: {f.reason}
              </span>
            </p>
          ))}
        </div>
      )}
      {verification && (
        <p className={cn("flex items-start gap-1.5", verification.ok || verification.settled ? "text-mint" : "text-amber")}>
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
          <span>
            {verification.settled === "corrected"
              ? `Corrected after a double-check: ${verification.model} found a mistake and ${verification.by ?? "a stronger model"} fixed it.`
              : verification.settled === "kept"
                ? `Double-checked twice: ${verification.model} had a doubt, and the answer held up.`
                : `Double-checked by ${verification.model}: ${verification.ok ? "looks correct." : verification.issues.join("; ")}`}
          </span>
        </p>
      )}
      {notes && notes.length > 0 && (
        <ul className="space-y-1">
          {notes.map((n, i) => (
            <li key={i} className="flex items-start gap-1.5 text-white/55">
              <Info className="mt-0.5 size-3.5 shrink-0" />
              {n}
            </li>
          ))}
        </ul>
      )}
      {trace && trace.length > 0 && (
        <ol className="relative space-y-1.5 border-l border-white/10 pl-4">
          {trace.map((t, i) => (
            <li key={i} className="relative">
              <span className="absolute -left-[19.5px] top-1.5 size-2 rounded-full bg-accent/70" />
              <span className="mr-2 font-mono text-[10.5px] text-white/35">{formatMs(t.ms)}</span>
              {t.text}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function Expandable({ label, children, defaultOpen = false }: { label: string; children: React.ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div>
      <button onClick={() => setOpen((v) => !v)} className="inline-flex items-center gap-1 text-xs text-white/45 transition hover:text-white" aria-expanded={open}>
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />
        {label}
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.2 }} className="overflow-hidden">
            <div className="pt-3">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

/* ------------------------------------------------------------------ Claude-style working indicator */

const SPARK_FRAMES = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];

/** The pulsing spark that says "working": cycles through star shapes like a terminal agent. */
export function SparkGlyph({ className, still = false }: { className?: string; still?: boolean }) {
  const [frame, setFrame] = useState(4);
  useEffect(() => {
    if (still) return;
    const reduce = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduce) return;
    const id = window.setInterval(() => setFrame((f) => (f + 1) % SPARK_FRAMES.length), 120);
    return () => window.clearInterval(id);
  }, [still]);
  return (
    <span aria-hidden className={cn("inline-block w-[1.1em] select-none text-center font-mono leading-none text-accent", className)}>
      {SPARK_FRAMES[still ? 4 : frame]}
    </span>
  );
}

const STAGE_VERB: Record<string, string> = {
  starting: "Reading",
  routing: "Routing",
  understanding: "Understanding",
  skills: "Loading skills",
  repos: "Reading the repo",
  plugin: "Researching",
  vision: "Looking",
  planning: "Planning",
  designing: "Designing",
  coding: "Building",
  reviewing: "Reviewing",
  repairing: "Fixing",
  polishing: "Polishing",
  editing: "Editing",
  drafting: "Drafting",
  synthesizing: "Synthesizing",
  verifying: "Double-checking",
  sandbox: "Starting the sandbox",
  tools: "Working",
  switching: "Switching models",
  image: "Painting",
};
const WAITING_VERBS = ["Thinking", "Pondering", "Reasoning", "Working it out", "Connecting the dots", "Considering", "Mulling it over"];

function useVerb(live: LiveState, elapsed: number): string {
  if (live.firstTokenAt && !live.agent) return "Writing";
  const fixed = STAGE_VERB[live.stage];
  if (fixed && live.stage !== "generating") return fixed;
  if (live.reasoning) return "Thinking";
  return WAITING_VERBS[Math.floor(elapsed / 3200) % WAITING_VERBS.length];
}

function formatTokens(chars: number): string {
  const tokens = Math.round(chars / 4);
  return tokens >= 1000 ? `${(tokens / 1000).toFixed(1)}k` : String(tokens);
}

/** Thinking text: streams live while the model thinks, then folds into "Thought for 8s". */
export function ThoughtBlock({ text, ms, live = false }: { text: string; ms?: number | null; live?: boolean }) {
  const [open, setOpen] = useState(live);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => setOpen(live), [live]);
  useEffect(() => {
    if (live && open && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text, live, open]);
  const seconds = ms ? Math.max(1, Math.round(ms / 1000)) : null;
  const label = live ? "Thinking" : seconds ? `Thought for ${seconds}s` : "Thoughts";
  return (
    <div className="text-sm">
      <button
        onClick={() => setOpen((v) => !v)}
        className="group/t inline-flex items-center gap-1.5 rounded-md py-0.5 text-white/55 transition hover:text-white"
        aria-expanded={open}
      >
        <span className={cn(live && "shimmer-text")}>{label}</span>
        <ChevronDown className={cn("size-3.5 transition-transform", open ? "rotate-0" : "-rotate-90")} />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.2 }} className="overflow-hidden">
            <div
              ref={box}
              className={cn(
                "mt-1.5 overflow-y-auto border-l-2 border-white/10 pl-3.5 text-[13px] leading-relaxed text-white/55 whitespace-pre-wrap",
                live ? "thought-fade max-h-44" : "max-h-80",
              )}
            >
              {text.trim()}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function TodoList({ steps }: { steps: PlanStep[] }) {
  return (
    <ol className="space-y-1 font-mono text-[12.5px]">
      {steps.map((s) => {
        const done = s.status === "done";
        const running = s.status === "running";
        return (
          <li key={s.id} className="flex items-center gap-2">
            <span className={cn("w-4 text-center", done ? "text-mint" : running ? "text-accent" : s.status === "failed" ? "text-rose" : "text-white/30")}>
              {done ? "✓" : running ? <SparkGlyph className="w-4" /> : s.status === "failed" ? "✕" : "○"}
            </span>
            <span className={cn(done ? "text-white/45 line-through decoration-white/20" : running ? "text-white" : "text-white/60")}>
              {s.title || ROLE_LABEL[s.role] || s.role}
            </span>
            {s.model && <span className="truncate text-white/35">· {s.model.name}</span>}
            {s.ms !== undefined && <span className="ml-auto text-white/30">{formatMs(s.ms)}</span>}
          </li>
        );
      })}
    </ol>
  );
}

/** Live panel shown while an answer is being produced. */
export function ThinkingPanel({ live, compact = false }: { live: LiveState; compact?: boolean }) {
  const elapsed = useElapsed(live.startedAt);
  const streaming = Boolean(live.firstTokenAt);
  const candidates = useMemo(() => live.candidates ?? [], [live.candidates]);
  const steps = live.steps ?? [];
  const lastFallback = live.fallbacks.at(-1);
  const verb = useVerb(live, elapsed);
  const written = Object.values(live.lanes).reduce((n, l) => n + l.text.length, 0) + live.reasoning.length;
  const thinkMs = live.firstTokenAt ? live.firstTokenAt - live.startedAt : undefined;

  if (compact) return <LegacyThinkingPanel live={live} compact />;

  return (
    <div className="space-y-2.5" aria-live="polite">
      {/* The working line: spark, verb, what is happening, time and tokens. */}
      {!(streaming && !live.agent && steps.length === 0) && (
        <div className="flex items-baseline gap-2 text-sm">
          <SparkGlyph className="text-base" />
          <span className="shimmer-text font-medium">{verb}…</span>
          <span className="font-mono text-xs tabular-nums text-white/35">
            ({(elapsed / 1000).toFixed(0)}s{written > 40 ? ` · ↓ ${formatTokens(written)} tokens` : ""})
          </span>
        </div>
      )}
      {!streaming && live.stage !== "switching" && (
        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            key={live.statusText}
            initial={{ opacity: 0, x: -4 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            className="truncate pl-6 text-[13px] text-white/45"
          >
            <span className="mr-1.5 text-white/25">⎿</span>
            {live.statusText}
          </motion.p>
        </AnimatePresence>
      )}

      {live.brief && !streaming && (
        <p className="pl-6 text-[13px] text-white/55">
          <span className="text-white/35">Goal: </span>
          {live.brief}
        </p>
      )}
      {live.skills && live.skills.length > 0 && (
        <div className="flex flex-wrap gap-1.5 pl-6">
          {live.skills.map((s) => (
            <span key={s} className="rounded-md border border-accent/30 bg-accent/[0.07] px-2 py-0.5 text-[11.5px] text-accent">
              Skill · {s}
            </span>
          ))}
        </div>
      )}

      {lastFallback && (
        <motion.p initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="flex items-center gap-1.5 pl-6 text-xs text-amber">
          <Repeat2 className="size-3.5" /> {lastFallback.to.name} took over from {lastFallback.from.name}: {lastFallback.reason}
        </motion.p>
      )}

      {steps.length > 0 && (
        <div className="pl-6">
          <TodoList steps={steps} />
        </div>
      )}

      {live.reasoning && (
        <div className="pl-6">
          <ThoughtBlock text={live.reasoning} ms={thinkMs} live={!streaming} />
        </div>
      )}

      {!streaming && !live.reasoning && !live.images.length && !live.agent && steps.length === 0 && (
        <div className="space-y-2 pl-6 pt-1" aria-hidden>
          <div className="skeleton h-2.5 w-[88%] rounded" />
          <div className="skeleton h-2.5 w-[70%] rounded" />
        </div>
      )}

      {(live.trace.length > 0 || candidates.length > 0) && (
        <div className="pl-6">
          <Expandable label={live.selected ? `${live.selected.name}${live.selected.is_mock ? " (simulated)" : ""} · how I decided` : "How I decided"}>
            <DecisionDetails
              classification={live.classification}
              candidates={candidates}
              weights={live.weights}
              trace={live.trace}
              strategyLabel={live.strategyLabel}
              fallbacks={live.fallbacks.map((f) => ({ from: f.from.name, to: f.to.name, reason: f.reason }))}
            />
          </Expandable>
        </div>
      )}
    </div>
  );
}

/** The landing-page demo keeps the original card with the robot. */
function LegacyThinkingPanel({ live, compact = false }: { live: LiveState; compact?: boolean }) {
  const elapsed = useElapsed(live.startedAt);
  const robot = useLiveRobot(live);
  const streaming = Boolean(live.firstTokenAt);
  const selectedId = live.selected?.id;
  const candidates = useMemo(() => live.candidates ?? [], [live.candidates]);
  const showGraph = candidates.length > 0 && !live.compare;
  const steps = live.steps ?? [];
  const lastFallback = live.fallbacks.at(-1);

  return (
    <div className={cn("relative overflow-hidden rounded-xl border border-white/[0.07] bg-white/[0.025]", streaming ? "p-3" : "p-4")}>
      <div className="flex items-start gap-3">
        {/* In compact mode (landing demo) the patrolling robot above the card plays these states. */}
        {!compact && (
          <div className="-my-2 shrink-0">
            <Robot state={robot.state} nonce={robot.nonce} size={streaming ? 40 : 58} look={false} />
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <div className="relative min-w-0 flex-1 rounded-xl rounded-tl-sm border border-white/10 bg-ink-800/80 px-3 py-1.5 text-sm text-white/85">
              <AnimatePresence mode="wait" initial={false}>
                <motion.p
                  key={live.statusText}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.18 }}
                  className="truncate"
                  aria-live="polite"
                >
                  {live.statusText}
                </motion.p>
              </AnimatePresence>
            </div>
            <span className="shrink-0 font-mono text-xs tabular-nums text-white/40">{(elapsed / 1000).toFixed(1)}s</span>
          </div>
          {!streaming && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {live.classification && <ClassChips c={live.classification} />}
              {live.selected && (
                <span className="text-[11px] text-white/50">
                  → <span className="text-accent">{live.selected.name}</span>
                  {live.selected.is_mock && <span className="ml-1 text-white/35">(simulated)</span>}
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {lastFallback && (
        <motion.p initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="mt-2 flex items-center gap-1.5 text-xs text-amber">
          <Repeat2 className="size-3.5" /> Switching to a backup model: {lastFallback.from.name} → {lastFallback.to.name}
        </motion.p>
      )}

      {(showGraph || steps.length > 0) && (
        <div className={cn("mt-3 grid gap-4", showGraph && steps.length > 0 && "md:grid-cols-2")}>
          {showGraph && !streaming && <RouterMini candidates={candidates} selectedId={selectedId} />}
          {steps.length > 0 && <PlanSteps steps={steps} />}
        </div>
      )}

      {live.reasoning && (
        <div className="mt-3">
          <Expandable label="Model reasoning (live)">
            <p className="max-h-40 overflow-y-auto whitespace-pre-wrap font-mono text-[11.5px] leading-relaxed text-white/50">{live.reasoning.slice(-1200)}</p>
          </Expandable>
        </div>
      )}

      {!streaming && !live.images.length && (
        <div className="mt-4 space-y-2" aria-hidden>
          <div className="skeleton h-3 w-[92%] rounded" />
          <div className="skeleton h-3 w-[78%] rounded" />
          <div className="skeleton h-3 w-[64%] rounded" />
        </div>
      )}

      {!compact && (live.trace.length > 0 || candidates.length > 0) && (
        <div className="mt-3">
          <Expandable label="How I decided">
            <DecisionDetails
              classification={live.classification}
              candidates={candidates}
              weights={live.weights}
              trace={live.trace}
              strategyLabel={live.strategyLabel}
              fallbacks={live.fallbacks.map((f) => ({ from: f.from.name, to: f.to.name, reason: f.reason }))}
            />
          </Expandable>
        </div>
      )}
    </div>
  );
}
