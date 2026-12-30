"use client";
import { AppWindow, Blocks, CalendarClock, Check, ChevronRight, Circle, FileCode2, FileText, Globe, Hand, Laptop, Loader2, Search, ShieldQuestion, SquareTerminal, X } from "lucide-react";
import { useState } from "react";
import { SANDBOX_LABEL, stripToolTags, toolSummary } from "@/lib/agent";
import { cn, formatMs } from "@/lib/format";
import type { AgentStep, AgentTool, AgentToolName, ChatMessage, TodoItem } from "@/lib/types";
import { formatBytes } from "@/lib/uploads";
import { Markdown } from "./Markdown";

export type ComputerTab = "terminal" | "browser" | "files";

const ICON: Record<AgentToolName, typeof SquareTerminal> = {
  run: SquareTerminal,
  write: FileCode2,
  read: FileText,
  browse: Globe,
  search: Search,
  preview: AppWindow,
  app: Blocks,
  pc: Laptop,
  handover: Hand,
  schedule: CalendarClock,
};

const TAB_FOR: Record<AgentToolName, ComputerTab> = {
  run: "terminal",
  write: "files",
  read: "files",
  browse: "browser",
  search: "browser",
  preview: "browser",
  app: "terminal",
  pc: "terminal",
  schedule: "terminal",
  handover: "terminal",
};

/** Who is asking, for the title of the Allow / Deny card. */
function askTitle(tool: AgentTool): string {
  if (tool.approval?.action === "handover") return "Your turn";
  if (tool.tool === "schedule") return "Lumisk wants to schedule this";
  if (tool.tool === "app") return `Lumisk wants to do this in ${tool.approval?.device || "your app"}`;
  return "Lumisk wants to do this on your computer";
}

/** Allow / Deny for something that happens outside Lumisk. Answering from any device works. */
function ApprovalCard({ tool }: { tool: AgentTool }) {
  const approval = tool.approval!;
  const [busy, setBusy] = useState<"" | "allow" | "chat" | "deny">("");
  const [problem, setProblem] = useState("");
  async function answer(allow: boolean, forChat = false) {
    setBusy(allow ? (forChat ? "chat" : "allow") : "deny");
    setProblem("");
    try {
      const res = await fetch(`/api/engine/devices/approvals/${encodeURIComponent(approval.id)}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ allow, for_chat: forChat }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => null);
        setProblem(data?.error?.message ?? "That didn't go through. Try again.");
        setBusy("");
      }
    } catch {
      setProblem("You seem to be offline. Try again.");
      setBusy("");
    }
  }
  const turn = approval.action === "handover";   // something only you should do: signing in, a code, a payment
  if (approval.state !== "pending") {
    const said = turn ? (approval.state === "allow" ? "You said it's done." : approval.state === "deny" ? "You stopped here." : "No answer in time, so Lumisk stopped here.")
      : approval.state === "allow" ? "You allowed this." : approval.state === "deny" ? "You declined this, so it wasn't done." : "No answer in time, so it wasn't done.";
    return <p className={cn("px-3 pb-2 text-xs", approval.state === "allow" ? "text-white/40" : "text-amber")}>{said}</p>;
  }
  return (
    <div role="group" aria-label={turn ? "Your turn" : "Allow this action?"} className="mx-3 mb-3 rounded-md border border-accent/30 bg-accent/[0.06] p-3">
      <div className="flex gap-2.5">
        {turn ? <Hand className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden /> : <ShieldQuestion className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />}
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-white/90">{askTitle(tool)}</p>
          {turn ? <p className="mt-1.5 text-sm leading-relaxed text-white/75">{approval.text}{/\bdone\b/i.test(approval.text) ? "" : " Press Done when you’ve finished."}</p>
            : <pre className="mt-1.5 max-h-48 overflow-auto font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap text-white/75">{approval.text}</pre>}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2 pl-6.5">
        <button type="button" disabled={!!busy} onClick={() => answer(true)}
          className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-ink hover:opacity-90 disabled:opacity-50">
          {turn ? (busy === "allow" ? "Carrying on…" : "Done") : busy === "allow" ? "Allowing…" : "Allow"}
        </button>
        {!approval.once && !turn && (
          <button type="button" disabled={!!busy} onClick={() => answer(true, true)}
            className="rounded-md border border-white/15 px-3 py-1.5 text-sm text-white/85 hover:bg-white/[0.05] disabled:opacity-50">
            {busy === "chat" ? "Allowing…" : "Allow for this chat"}
          </button>
        )}
        <button type="button" disabled={!!busy} onClick={() => answer(false)}
          className="rounded-md px-3 py-1.5 text-sm text-white/70 hover:bg-white/[0.05] hover:text-white disabled:opacity-50">
          {turn ? (busy === "deny" ? "Stopping…" : "Stop") : busy === "deny" ? "Declining…" : "Deny"}
        </button>
      </div>
      {problem && <p role="alert" className="mt-2 pl-6.5 text-xs text-rose">{problem}</p>}
    </div>
  );
}

function ToolRow({ tool, onOpen }: { tool: AgentTool; onOpen?: (tab: ComputerTab) => void }) {
  const [open, setOpen] = useState(false);
  const Icon = ICON[tool.tool] ?? SquareTerminal;
  const { verb, detail } = toolSummary(tool);
  const running = tool.status === "running";
  const failed = tool.ok === false;
  const output = (tool.output ?? "").trimEnd();
  return (
    <li className="rounded-lg border border-white/[0.07] bg-white/[0.02]">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-sm hover:bg-white/[0.03]"
      >
        <Icon className={cn("size-4 shrink-0", failed ? "text-rose" : "text-white/50")} aria-hidden />
        <span className="shrink-0 text-white/60">{verb}</span>
        <span className={cn("min-w-0 flex-1 truncate text-white/90", !["browse", "app", "schedule"].includes(tool.tool) && "font-mono text-[13px]")}>{detail}</span>
        {tool.file && tool.tool === "write" && <span className="shrink-0 text-xs text-white/40">{formatBytes(tool.file.size)}</span>}
        {tool.exit_code !== undefined && tool.exit_code !== 0 && (
          <span className="shrink-0 rounded-md border border-rose/30 px-1.5 py-0.5 font-mono text-[11px] text-rose">
            {tool.timed_out ? "timed out" : `exit ${tool.exit_code}`}
          </span>
        )}
        {running ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin text-accent" aria-label="Running" />
        ) : failed ? (
          <X className="size-3.5 shrink-0 text-rose" aria-label="Failed" />
        ) : (
          <Check className="size-3.5 shrink-0 text-mint" aria-label="Done" />
        )}
        {tool.ms !== undefined && <span className="hidden shrink-0 text-xs text-white/35 sm:inline">{formatMs(tool.ms)}</span>}
        <ChevronRight className={cn("size-3.5 shrink-0 text-white/30 transition-transform", open && "rotate-90")} aria-hidden />
      </button>
      {tool.approval && <ApprovalCard tool={tool} />}
      {tool.image_url && (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={tool.image_url} alt={`Screenshot of ${tool.device ?? "your computer"}`}
          className="mx-3 mb-3 max-h-80 w-[calc(100%-1.5rem)] rounded-md border border-white/10 object-contain" />
      )}
      {open && (
        <div className="border-t border-white/[0.06] px-3 pt-2 pb-3">
          {output ? (
            <pre className="scrollbar-thin max-h-72 overflow-auto theme-dark rounded-md bg-[#0e0e0d] p-3 font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap text-white/80">
              {tool.tool === "run" && <span className="text-accent">$ </span>}
              {tool.tool === "run" ? `${tool.input.command ?? ""}\n${output}` : output}
            </pre>
          ) : (
            <p className="text-xs text-white/40">{running ? "Working…" : "No output."}</p>
          )}
          {onOpen && tool.tool !== "app" && tool.tool !== "schedule" && (
            <button type="button" onClick={() => onOpen(TAB_FOR[tool.tool])} className="mt-2 text-xs text-accent hover:underline">
              Open in {TAB_FOR[tool.tool] === "terminal" ? "Terminal" : TAB_FOR[tool.tool] === "browser" ? "Browser" : "Files"}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

function StepView({ step, onOpen }: { step: AgentStep; onOpen?: (tab: ComputerTab) => void }) {
  return (
    <div className="space-y-2">
      {step.text && (
        <div className="text-[0.95rem] text-white/80">
          <Markdown text={step.text} />
        </div>
      )}
      {step.tools.length > 0 && (
        <ul className="space-y-1.5">
          {step.tools.map((tool) => (
            <ToolRow key={tool.id} tool={tool} onOpen={onOpen} />
          ))}
        </ul>
      )}
    </div>
  );
}

/** The plan, ticked off as it goes. Folds up once everything is done. */
function Checklist({ items, working }: { items: TodoItem[]; working: boolean }) {
  const done = items.filter((t) => t.status === "done").length;
  const [open, setOpen] = useState<boolean | null>(null);
  const shown = open ?? working;
  return (
    <div className="rounded-xl border border-white/[0.08] bg-white/[0.02]">
      <button type="button" onClick={() => setOpen(!shown)} aria-expanded={shown} className="flex w-full items-center gap-2.5 px-3.5 py-2.5 text-left text-sm">
        <span className="font-medium text-white/85">{working ? "Plan" : done === items.length ? "Plan finished" : "Plan"}</span>
        <span className="text-xs text-white/45">
          {done} of {items.length} done
        </span>
        <span className="ml-2 h-1 flex-1 overflow-hidden rounded-full bg-white/[0.08]" aria-hidden>
          <span className="block h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${(100 * done) / items.length}%` }} />
        </span>
        <ChevronRight className={cn("size-3.5 shrink-0 text-white/35 transition-transform", shown && "rotate-90")} aria-hidden />
      </button>
      {shown && (
        <ol className="space-y-1.5 px-3.5 pb-3 text-sm">
          {items.map((t, i) => {
            const now = t.status === "doing" && working;
            return (
              <li key={i} className="flex items-start gap-2.5" aria-current={now ? "step" : undefined}>
                {t.status === "done" ? (
                  <Check className="mt-0.5 size-4 shrink-0 text-mint" aria-label="Done" />
                ) : now ? (
                  <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-accent" aria-label="Working on it" />
                ) : (
                  <Circle className="mt-0.5 size-4 shrink-0 text-white/25" aria-label="To do" />
                )}
                <span className={t.status === "done" ? "text-white/45" : now ? "text-white" : "text-white/65"}>{t.text}</span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

/** What the agent did, step by step. The final answer itself is the message text, shown below this. */
export function AgentTimeline({ message, onOpen }: { message: ChatMessage; onOpen?: (tab: ComputerTab) => void }) {
  const live = message.live?.agent;
  const saved = message.meta.agent;
  const streaming = message.status === "streaming";
  const steps = live?.steps ?? saved?.steps ?? [];
  // The last step without tools is the final answer: it's the message text, so it isn't repeated here.
  const shown = !streaming && steps.length && !steps[steps.length - 1].tools.length ? steps.slice(0, -1) : steps;
  const writing = streaming ? stripToolTags(message.live?.lanes[`step${steps.length}`]?.text ?? "") : "";
  const kind = live?.sandbox?.kind ?? saved?.sandbox;
  const sandboxProblem = live?.sandbox?.status === "error" ? live.sandbox.message : null;
  const todo = live?.todo ?? saved?.todo ?? [];
  if (!shown.length && !writing && !kind && !todo.length) return null;

  return (
    <section aria-label="What the agent did" className="space-y-3">
      {todo.length > 0 && <Checklist items={todo} working={streaming} />}
      {kind && kind !== "off" && (
        <p className="flex items-center gap-2 text-xs text-white/45">
          <span className={cn("size-1.5 rounded-full", kind === "e2b" ? "bg-mint" : kind === "demo" ? "bg-amber" : "bg-white/30")} />
          {live?.sandbox?.status === "starting" ? "Starting the sandbox…" : SANDBOX_LABEL[kind]}
          {onOpen && (
            <button type="button" onClick={() => onOpen("terminal")} className="text-accent hover:underline">
              Show computer
            </button>
          )}
        </p>
      )}
      {sandboxProblem && <p className="text-sm text-amber">{sandboxProblem}</p>}
      {shown.map((step, i) => (
        <StepView key={i} step={step} onOpen={onOpen} />
      ))}
      {writing && (
        <div className="text-[0.95rem] text-white/80">
          <Markdown text={writing} streaming />
        </div>
      )}
    </section>
  );
}
