"use client";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  FileCheck2,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Globe,
  ImageIcon,
  Link2,
  Mic,
  Pencil,
  Puzzle,
  RefreshCw,
  Repeat2,
  Shuffle,
  Users,
  X,
  Zap,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn, formatMs } from "@/lib/format";
import { hostOf, safeHref, TOOL_LABEL } from "@/lib/plugins";
import type { ChatMessage, ImageRef, Lane, ModelRef, PublicModel, Source } from "@/lib/types";
import { fileUrl, formatBytes } from "@/lib/uploads";
import { LogoMark } from "../brand/Logo";
import { copyText } from "./CodeBlock";
import { Markdown } from "./Markdown";
import { DecisionDetails, Expandable, ThinkingPanel, ThoughtBlock } from "./Thinking";
import { splitSite, WebsiteArtifact } from "./WebsiteArtifact";
import { AgentTimeline, type ComputerTab } from "./AgentTimeline";
import { isAgentMessage } from "@/lib/agent";

export interface MessageActions {
  onRegenerate?: (model?: string | null) => void;
  onRetry?: () => void;
  /** Send the same message again with Auto (shown when a picked model couldn't answer). */
  onUseAuto?: () => void;
  /** Agent mode: show the agent's computer (Terminal, Browser or Files). */
  onOpenComputer?: (tab: ComputerTab) => void;
  onEdit?: (instruction: string) => void;
  /** The last thing you sent: change the words and get a new answer. */
  onEditMessage?: (text: string) => void;
  onUpgrade?: () => void;
}

function Caret() {
  return <span className="animate-caret ml-0.5 inline-block h-4 w-[7px] translate-y-[3px] rounded-[1px] bg-accent" aria-hidden />;
}

function Lightbox({ image, onClose }: { image: ImageRef | null; onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!image) return;
    const opener = document.activeElement as HTMLElement | null;
    close.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      opener?.focus();
    };
  }, [image, onClose]);
  return (
    <AnimatePresence>
      {image && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[80] grid place-items-center bg-black/85 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label={image.name}
          onClick={onClose}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={fileUrl(image.file_id)} alt={image.name} className="max-h-[85vh] max-w-full rounded-xl object-contain shadow-2xl" onClick={(e) => e.stopPropagation()} />
          <div className="absolute top-4 right-4 flex gap-2" onClick={(e) => e.stopPropagation()}>
            <a href={fileUrl(image.file_id, true)} className="rounded-full bg-white/10 p-2 text-white hover:bg-white/20" aria-label={`Download ${image.name}`}>
              <Download className="size-4" />
            </a>
            <button ref={close} onClick={onClose} className="rounded-full bg-white/10 p-2 text-white hover:bg-white/20" aria-label="Close">
              <X className="size-4" />
            </button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function FileKindIcon({ kind }: { kind?: string }) {
  if (kind === "data") return <FileSpreadsheet className="size-3.5 text-mint" />;
  if (kind === "folder") return <FolderOpen className="size-3.5 text-amber" />;
  if (kind === "text") return <FileCode2 className="size-3.5 text-accent" />;
  return <FileText className="size-3.5 text-accent" />;
}

function UserBubble({ message, onEdit, compact }: { message: ChatMessage; onEdit?: (text: string) => void; compact?: boolean }) {
  const [draft, setDraft] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const editing = draft !== null && Boolean(onEdit);
  const save = () => {
    const text = (draft ?? "").trim();
    if (!text) return;
    setDraft(null);
    if (text !== message.content) onEdit?.(text);
  };
  const pasted = message.meta.attachments ?? [];
  const uploaded = message.meta.files ?? [];
  const images = message.meta.image_files ?? [];
  const carried = message.meta.context_images ?? [];
  const [open, setOpen] = useState<ImageRef | null>(null);
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }} className="group/user flex justify-end">
      <div className={cn("flex flex-col items-end space-y-2", editing ? "w-full" : "max-w-[85%]")}>
        {images.length > 0 && (
          <div className={cn("grid gap-1.5", images.length === 1 ? "grid-cols-1" : images.length === 2 || images.length === 4 ? "grid-cols-2" : "grid-cols-3")}>
            {images.map((img) => (
              <button
                key={img.file_id}
                onClick={() => setOpen(img)}
                className="overflow-hidden rounded-xl border border-white/10 bg-white/5 transition hover:border-white/25"
                aria-label={`Open ${img.name}`}
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={fileUrl(img.file_id)}
                  alt={img.name}
                  loading="lazy"
                  width={img.width ?? undefined}
                  height={img.height ?? undefined}
                  className={cn("object-cover", images.length === 1 ? "max-h-64 w-auto max-w-full" : "size-28 sm:size-32")}
                />
              </button>
            ))}
          </div>
        )}
        {(uploaded.length > 0 || pasted.length > 0) && (
          <div className="flex flex-wrap justify-end gap-1.5">
            {uploaded.map((f) => (
              <a
                key={f.file_id}
                href={fileUrl(f.file_id, true)}
                className="inline-flex max-w-[260px] items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-2 py-1 text-xs text-white/75 hover:border-white/25"
                title={`Download ${f.name}`}
              >
                <FileKindIcon kind={f.kind} />
                <span className="truncate">{f.name}</span>
                <span className="shrink-0 text-white/35">{formatBytes(f.size)}</span>
              </a>
            ))}
            {pasted.map((f, i) => (
              <span key={`${f.name}-${i}`} className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-2 py-1 text-xs text-white/70">
                <FileText className="size-3.5 text-accent" /> {f.name}
              </span>
            ))}
          </div>
        )}
        {message.meta.voice && (
          <span className="inline-flex items-center gap-1 text-[11px] text-white/35" title="Said in voice chat">
            <Mic className="size-3" /> spoken
          </span>
        )}
        {carried.length > 0 && images.length === 0 && (
          <span className="inline-flex items-center gap-1 text-[11px] text-white/35" title="Sent again so the model could see what you're asking about">
            <ImageIcon className="size-3" /> about the earlier image
          </span>
        )}
        <Lightbox image={open} onClose={() => setOpen(null)} />
        {editing ? (
          <form
            className="w-full rounded-xl border border-white/10 bg-ink-850 p-3"
            onSubmit={(e) => {
              e.preventDefault();
              save();
            }}
          >
            <textarea
              autoFocus
              value={draft ?? ""}
              rows={Math.min(10, Math.max(2, (draft ?? "").split("\n").length))}
              onChange={(e) => setDraft(e.target.value)}
              onFocus={(e) => e.target.setSelectionRange(e.target.value.length, e.target.value.length)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setDraft(null);
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  save();
                }
              }}
              aria-label="Edit your message"
              className="scrollbar-thin w-full resize-none bg-transparent text-base leading-relaxed text-white focus:outline-none"
            />
            <div className="mt-2 flex items-center justify-end gap-2">
              <span className="mr-auto text-xs text-white/45">Saving replaces the answer below.</span>
              <button type="button" onClick={() => setDraft(null)} className="rounded-lg px-3 py-1.5 text-sm text-white/70 hover:bg-white/[0.06] hover:text-white">
                Cancel
              </button>
              <button type="submit" disabled={!draft?.trim()} className="bg-brand rounded-lg px-3 py-1.5 text-sm font-medium text-ink-950 disabled:opacity-40">
                Save and resend
              </button>
            </div>
          </form>
        ) : (
          message.content && (
            <div className="rounded-xl rounded-br-md bg-white/[0.07] px-4 py-2.5 text-base leading-relaxed whitespace-pre-wrap text-white">
              {message.content}
            </div>
          )
        )}
        {!editing && !compact && message.content && (
          <div className="flex gap-0.5 opacity-70 transition group-hover/user:opacity-100 focus-within:opacity-100 sm:opacity-0">
            {onEdit && (
              <button onClick={() => setDraft(message.content)} className="rounded-md p-1.5 text-white/50 hover:bg-white/10 hover:text-white" aria-label="Edit message" title="Edit">
                <Pencil className="size-3.5" />
              </button>
            )}
            <button
              onClick={async () => {
                if (await copyText(message.content)) {
                  setCopied(true);
                  window.setTimeout(() => setCopied(false), 1400);
                }
              }}
              className="rounded-md p-1.5 text-white/50 hover:bg-white/10 hover:text-white"
              aria-label="Copy message"
              title="Copy"
            >
              {copied ? <Check className="size-3.5 text-mint" /> : <Copy className="size-3.5" />}
            </button>
          </div>
        )}
      </div>
    </motion.div>
  );
}

/** Numbered web sources the plugins gave the models; the answer cites them as [1], [2]… */
function Sources({ sources }: { sources: Source[] }) {
  return (
    <div>
      <p className="mb-1.5 text-[11px] font-medium tracking-wider text-white/40 uppercase">Sources</p>
      <ol className="flex flex-wrap gap-1.5">
        {sources.map((s) => {
          const href = safeHref(s.url);
          return (
            <li key={`${s.n}-${s.url}`} className="max-w-full">
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer nofollow ugc"
                title={`${s.title}\n${s.url}`}
                className="inline-flex max-w-[280px] items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1 text-xs text-white/70 transition hover:border-accent/40 hover:text-white"
              >
                <span className="font-mono text-[10.5px] text-accent">{s.n}</span>
                {s.kind === "page" ? <Link2 className="size-3 shrink-0 text-white/40" /> : <Globe className="size-3 shrink-0 text-white/40" />}
                <span className="truncate">{hostOf(s.url)}</span>
                <span className="hidden truncate text-white/40 sm:inline">· {s.title}</span>
              </a>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** "Routed to X · 1.2s · 3 credits" with a "why?" explanation. */
export function RouteBadge({ message }: { message: ChatMessage }) {
  const [open, setOpen] = useState(false);
  const m = message.meta;
  if (!m.model && !m.strategy) return null;
  const multi = m.team && m.team.length > 1;
  const lanes = m.lanes?.length;
  const label = lanes
    ? `Compared ${lanes} models`
    : multi
      ? `${m.strategy === "pipeline" ? "Built" : "Answered"} by ${new Set(m.team!.map((t) => t.model)).size} models`
      : `Routed to ${m.model?.name ?? "a model"}`;
  return (
    <div className="relative">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-white/45">
        <span className="inline-flex items-center gap-1.5">
          {multi ? <Users className="size-3.5 text-accent" /> : <Zap className="size-3.5 text-accent" />}
          <span className="text-white/70">{label}</span>
        </span>
        {m.duration_ms !== undefined && <span>· {formatMs(m.duration_ms)}</span>}
        {m.credits !== undefined && <span>· {m.credits === 0 ? "free try" : `${m.credits} credit${m.credits === 1 ? "" : "s"}`}</span>}
        {m.fallbacks && m.fallbacks.length > 0 && (
          <span className="inline-flex items-center gap-1 text-amber/80">
            · <Repeat2 className="size-3" /> {m.fallbacks.length} failover{m.fallbacks.length > 1 ? "s" : ""}
          </span>
        )}
        {m.tools && m.tools.length > 0 && (
          <span className="inline-flex items-center gap-1" title="Plugins that ran before the models answered">
            · <Puzzle className="size-3 text-accent" /> {m.tools.map((t) => TOOL_LABEL[t] ?? t).join(", ")}
          </span>
        )}
        {m.code_check && (
          <span
            className={cn("inline-flex items-center gap-1", m.code_check.broken > m.code_check.fixed && "text-amber/80")}
            title="Python and JSON blocks are parsed (never run); blocks that don't parse go to a second model for a fix"
          >
            · <FileCheck2 className="size-3" />
            {m.code_check.broken === 0
              ? "code parses"
              : m.code_check.fixed === m.code_check.broken
                ? `code fixed by ${m.code_check.model ?? "a second model"}`
                : `${m.code_check.broken - m.code_check.fixed} block${m.code_check.broken - m.code_check.fixed > 1 ? "s" : ""} don't parse`}
          </span>
        )}
        {m.auto_team && (
          <span className="rounded-md border border-accent/25 px-1.5 py-px text-[10px] uppercase tracking-wider text-accent/80" title="This looked hard, so Team mode switched on by itself">
            auto team
          </span>
        )}
        {m.simulated && <span className="rounded-md border border-white/10 px-1.5 py-px text-[10px] uppercase tracking-wider text-white/40">simulated</span>}
        <button onClick={() => setOpen((v) => !v)} className="rounded-lg px-1.5 text-accent/80 underline decoration-dotted underline-offset-2 hover:text-accent" aria-expanded={open}>
          why?
        </button>
      </div>
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.15 }}
            className="glass-strong mt-2 rounded-xl p-4"
          >
            {m.reason && m.model && (
              <p className="mb-3 text-sm text-white/80">
                <strong className="text-white">{m.model.name}</strong> was chosen: {m.reason}.
              </p>
            )}
            {m.team && m.team.length > 1 && (
              <div className="mb-3 flex flex-wrap gap-1.5">
                {m.team.map((t, i) => (
                  <span key={i} className="rounded-md border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[11px] text-white/70">
                    {t.role}: <span className="text-white">{t.model}</span> <span className="text-white/35">{formatMs(t.ms)}</span>
                  </span>
                ))}
              </div>
            )}
            <DecisionDetails
              classification={{ label: m.intent_label, difficulty: m.difficulty, method: m.method, signals: m.signals }}
              candidates={m.candidates}
              weights={m.weights}
              fallbacks={m.fallbacks}
              notes={m.notes}
              verification={m.verification}
              strategyLabel={m.strategy_label}
            />
            {m.trace && m.trace.length > 0 && (
              <div className="mt-4">
                <Expandable label="Full timeline">
                  <DecisionDetails trace={m.trace} />
                </Expandable>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function LaneCard({ lane, streaming }: { lane: { model?: ModelRef; text: string; ms?: number; ttft_ms?: number | null; tokens?: number; error?: string }; streaming: boolean }) {
  return (
    <div className="flex min-w-0 flex-col rounded-xl border border-white/[0.08] bg-white/[0.02]">
      <div className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2">
        <span className="size-2 rounded-full bg-accent" />
        <span className="truncate text-sm font-medium text-white">{lane.model?.name ?? "Waiting…"}</span>
        <span className="ml-auto shrink-0 font-mono text-[10.5px] text-white/35">
          {lane.ms !== undefined ? `${formatMs(lane.ms)}${lane.ttft_ms ? ` · first token ${formatMs(lane.ttft_ms)}` : ""}` : streaming ? "…" : ""}
        </span>
      </div>
      <div className="min-w-0 flex-1 px-3 py-2.5">
        {lane.error ? (
          <p className="text-sm text-rose/90">{lane.error}</p>
        ) : lane.text ? (
          <>
            <Markdown text={lane.text} streaming={streaming} />
            {streaming && <Caret />}
          </>
        ) : (
          <div className="space-y-2 py-1">
            <div className="skeleton h-3 w-[90%] rounded" />
            <div className="skeleton h-3 w-[70%] rounded" />
          </div>
        )}
      </div>
    </div>
  );
}

function CompareLanes({ message }: { message: ChatMessage }) {
  const streaming = message.status === "streaming";
  const lanes: Lane[] | { lane: string; model?: ModelRef; text: string }[] = streaming
    ? Object.entries(message.live?.lanes ?? {})
        .filter(([id]) => id.startsWith("compare-"))
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([id, l]) => ({ lane: id, model: l.model, text: l.text }))
    : (message.meta.lanes ?? []);
  if (!lanes.length) return null;
  return (
    <div className={cn("grid gap-3", lanes.length >= 3 ? "lg:grid-cols-3" : "md:grid-cols-2")}>
      {lanes.map((lane) => (
        <LaneCard key={lane.lane} lane={lane} streaming={streaming} />
      ))}
    </div>
  );
}

export function MessageView({
  message,
  isLast,
  downloadUrl,
  models,
  actions = {},
  compact = false,
}: {
  message: ChatMessage;
  isLast: boolean;
  downloadUrl?: string | null;
  models?: PublicModel[];
  actions?: MessageActions;
  compact?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [switchOpen, setSwitchOpen] = useState(false);
  const streaming = message.status === "streaming";
  const live = message.live;
  const strategy = message.meta.strategy ?? live?.strategy;
  const isCompare = strategy === "compare" || Boolean(live?.compare) || Boolean(message.meta.lanes?.length);
  const isWebsite = message.meta.artifact?.type === "website" || strategy === "pipeline" || strategy === "website_edit";
  const site = useMemo(() => (isWebsite ? splitSite(message.content) : null), [isWebsite, message.content]);
  const liveImages = live?.images ?? [];

  if (message.role === "user") return <UserBubble message={message} onEdit={actions.onEditMessage} compact={compact} />;

  const text = site ? site.before : message.content;
  const showText = !isCompare && text.trim().length > 0;

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.22 }} className="group flex">
      <div className="min-w-0 flex-1 space-y-3">
        {streaming && live && <ThinkingPanel live={live} compact={compact} />}

        {!streaming && message.meta.thinking && <ThoughtBlock text={message.meta.thinking} ms={message.meta.thinking_ms} />}
        {!streaming && !compact && message.meta.skills && message.meta.skills.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {message.meta.skills.map((s) => (
              <span key={s} className="rounded-md border border-white/10 px-2 py-0.5 text-[11.5px] text-white/50" title="A skill the engine used for this answer">
                Skill · {s}
              </span>
            ))}
          </div>
        )}

        {isAgentMessage(message) && <AgentTimeline message={message} onOpen={actions.onOpenComputer} />}

        {isCompare && <CompareLanes message={message} />}

        {showText && (
          <div>
            <Markdown text={text} streaming={streaming} />
            {streaming && !site?.html && <Caret />}
          </div>
        )}

        {site?.html && (
          <WebsiteArtifact
            html={site.html}
            title={message.meta.artifact?.title ?? "Your website"}
            streaming={streaming || !site.complete}
            issues={message.meta.artifact?.issues}
            downloadUrl={downloadUrl}
            onEdit={!streaming && isLast ? actions.onEdit : undefined}
          />
        )}
        {site?.after.trim() && <Markdown text={site.after} streaming={streaming} />}

        {streaming &&
          liveImages.map((img) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={img.url} src={img.url} alt={img.alt} className="max-h-[520px] rounded-xl border border-white/10" />
          ))}

        {message.status === "error" && message.error && (
          <div className="flex flex-wrap items-start gap-3 rounded-xl border border-rose/25 bg-rose/[0.06] px-4 py-3 text-sm">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-rose" />
            <p className="min-w-0 flex-1 text-white/85">{message.error.message}</p>
            <div className="flex gap-2">
              {message.error.upgrade && actions.onUpgrade && (
                <button onClick={actions.onUpgrade} className="bg-brand rounded-md px-3 py-1 text-xs font-medium text-ink-950">
                  {message.error.code === "trial_over" ? "Sign up free" : "Get credits"}
                </button>
              )}
              {message.error.pickAuto && actions.onUseAuto && (
                <button onClick={actions.onUseAuto} className="bg-brand rounded-md px-3 py-1 text-xs font-medium text-ink-950">
                  Use Auto
                </button>
              )}
              {message.error.retryable && actions.onRetry && (
                <button onClick={actions.onRetry} className="inline-flex items-center gap-1 rounded-md border border-white/15 px-3 py-1 text-xs text-white hover:bg-white/10">
                  <RefreshCw className="size-3" /> Retry
                </button>
              )}
            </div>
          </div>
        )}

        {message.status === "done" && message.meta.sources && message.meta.sources.length > 0 && <Sources sources={message.meta.sources} />}

        {message.status === "done" && (
          <div className="space-y-2">
            <RouteBadge message={message} />
            {!compact && (
              <div className="flex items-center gap-1 opacity-70 transition group-hover:opacity-100 sm:opacity-0 sm:group-focus-within:opacity-100">
                <button
                  onClick={async () => {
                    if (await copyText(message.content)) {
                      setCopied(true);
                      window.setTimeout(() => setCopied(false), 1400);
                    }
                  }}
                  className="rounded-md p-1.5 text-white/50 hover:bg-white/10 hover:text-white"
                  aria-label="Copy answer"
                  title="Copy"
                >
                  {copied ? <Check className="size-4 text-mint" /> : <Copy className="size-4" />}
                </button>
                {isLast && actions.onRegenerate && (
                  <>
                    <button onClick={() => actions.onRegenerate?.(null)} className="rounded-md p-1.5 text-white/50 hover:bg-white/10 hover:text-white" aria-label="Regenerate" title="Regenerate">
                      <RefreshCw className="size-4" />
                    </button>
                    {models && models.length > 0 && (
                      <div className="relative">
                        <button
                          onClick={() => setSwitchOpen((v) => !v)}
                          className="inline-flex items-center gap-1 rounded-md px-2 py-1.5 text-xs text-white/50 hover:bg-white/10 hover:text-white"
                          aria-expanded={switchOpen}
                        >
                          <Shuffle className="size-3.5" /> Try another model
                        </button>
                        <AnimatePresence>
                          {switchOpen && (
                            <motion.div
                              initial={{ opacity: 0, y: 4 }}
                              animate={{ opacity: 1, y: 0 }}
                              exit={{ opacity: 0, y: 4 }}
                              className="glass-strong scrollbar-thin absolute bottom-full left-0 z-30 mb-2 max-h-72 w-64 overflow-y-auto rounded-xl p-1"
                            >
                              {models.map((model) => (
                                <button
                                  key={model.id}
                                  disabled={model.locked}
                                  onClick={() => {
                                    setSwitchOpen(false);
                                    actions.onRegenerate?.(model.id);
                                  }}
                                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm text-white/80 hover:bg-white/10 disabled:opacity-40"
                                >
                                  <span className="truncate">{model.name}</span>
                                  <span className="shrink-0 text-[10.5px] text-white/35">{model.locked ? "Pro" : model.provider}</span>
                                </button>
                              ))}
                            </motion.div>
                          )}
                        </AnimatePresence>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        )}
        {isLast && !compact && message.status === "done" && <LogoMark className="mt-2 size-7" />}
      </div>
    </motion.div>
  );
}
