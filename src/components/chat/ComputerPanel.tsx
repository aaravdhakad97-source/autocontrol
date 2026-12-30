"use client";
import { Download, ExternalLink, File, Folder, Loader2, RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { hostOf, SANDBOX_LABEL, type ComputerState } from "@/lib/agent";
import { ENGINE_BASE } from "@/lib/api";
import { cn } from "@/lib/format";
import type { AgentFile } from "@/lib/types";
import { formatBytes } from "@/lib/uploads";
import type { ComputerTab } from "./AgentTimeline";

const TABS: { id: ComputerTab; label: string }[] = [
  { id: "terminal", label: "Terminal" },
  { id: "browser", label: "Browser" },
  { id: "files", label: "Files" },
];

function Terminal({ computer }: { computer: ComputerState }) {
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const last = computer.commands[computer.commands.length - 1];
  useEffect(() => {
    if (pinned.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [computer.commands.length, last?.output?.length, last?.status]);

  if (!computer.commands.length) {
    return <Empty text="Commands the agent runs, and their output, show up here." />;
  }
  return (
    <div
      ref={box}
      onScroll={(e) => {
        const el = e.currentTarget;
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      }}
      className="theme-dark scrollbar-thin h-full overflow-y-auto bg-[#0e0e0d] p-4 font-mono text-[12.5px] leading-relaxed"
      role="log"
      aria-label="Terminal output"
    >
      {computer.commands.map((cmd) => (
        <div key={cmd.id} className="mb-4">
          <p className="text-white/90">
            <span className="text-accent">$ </span>
            {cmd.input.command}
          </p>
          {cmd.output && <pre className="mt-1 whitespace-pre-wrap text-white/65">{cmd.output.trimEnd()}</pre>}
          {cmd.status === "running" && (
            <p className="mt-1 flex items-center gap-1.5 text-white/40">
              <Loader2 className="size-3 animate-spin" /> running
            </p>
          )}
          {cmd.status !== "running" && cmd.exit_code !== undefined && cmd.exit_code !== 0 && (
            <p className="mt-1 text-rose">{cmd.timed_out ? "stopped: took too long" : `exit code ${cmd.exit_code}`}</p>
          )}
        </div>
      ))}
    </div>
  );
}

function Browser({ computer }: { computer: ComputerState }) {
  const preview = computer.previews[computer.previews.length - 1];
  const [index, setIndex] = useState<number | null>(null);
  const pages = computer.pages;
  const page = pages[index ?? pages.length - 1];
  const [showPreview, setShowPreview] = useState(true);
  useEffect(() => setShowPreview(true), [preview?.url]);
  useEffect(() => setIndex(null), [pages.length]);

  if (!preview && !page) return <Empty text="Pages the agent opens, and apps it starts in the sandbox, show up here." />;
  const url = showPreview && preview ? preview.url : (page?.page?.url ?? "");
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b border-white/[0.07] px-3 py-2">
        <div className="min-w-0 flex-1 truncate rounded-md border border-white/10 bg-ink-950 px-2.5 py-1 font-mono text-xs text-white/70" title={url}>
          {url}
        </div>
        {url && (
          <a href={url} target="_blank" rel="noopener noreferrer" className="rounded-md p-1.5 text-white/55 hover:bg-white/[0.06] hover:text-white" aria-label="Open in a new tab">
            <ExternalLink className="size-4" />
          </a>
        )}
      </div>
      {(pages.length > 0 || preview) && (
        <div className="scrollbar-thin flex gap-1 overflow-x-auto border-b border-white/[0.07] px-2 py-1.5">
          {preview && (
            <button
              type="button"
              onClick={() => setShowPreview(true)}
              className={cn("shrink-0 rounded-md px-2 py-1 text-xs", showPreview ? "bg-white/[0.08] text-white" : "text-white/55 hover:text-white")}
            >
              App on port {preview.port}
            </button>
          )}
          {pages.map((p, i) => (
            <button
              key={p.id}
              type="button"
              onClick={() => {
                setShowPreview(false);
                setIndex(i);
              }}
              className={cn(
                "max-w-48 shrink-0 truncate rounded-md px-2 py-1 text-xs",
                !showPreview || !preview ? (p === page ? "bg-white/[0.08] text-white" : "text-white/55 hover:text-white") : "text-white/55 hover:text-white",
              )}
              title={p.page?.url}
            >
              {p.page?.title || hostOf(p.page?.url ?? "")}
            </button>
          ))}
        </div>
      )}
      {showPreview && preview ? (
        <iframe
          key={preview.url}
          src={preview.url}
          title={`App running on port ${preview.port}`}
          className="min-h-0 flex-1 bg-white"
          sandbox="allow-scripts allow-forms allow-same-origin allow-popups allow-modals"
          referrerPolicy="no-referrer"
        />
      ) : page ? (
        <article className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <h3 className="text-base font-semibold text-white">{page.page?.title || hostOf(page.page?.url ?? "")}</h3>
          <p className="mt-0.5 text-xs text-white/40">{hostOf(page.page?.url ?? "")} · reader view of what the agent read</p>
          <div className="mt-4 text-sm leading-relaxed whitespace-pre-wrap text-white/75">{page.output}</div>
        </article>
      ) : null}
    </div>
  );
}

type FileView = { path: string; text: string | null; error: string | null; loading: boolean };

function Files({ conversationId, computer }: { conversationId: string | null; computer: ComputerState }) {
  const [entries, setEntries] = useState<AgentFile[]>(computer.files);
  const [live, setLive] = useState(false);
  const [view, setView] = useState<FileView | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    if (!conversationId) return;
    setRefreshing(true);
    try {
      const res = await fetch(`${ENGINE_BASE}/agent/${conversationId}/files`, { credentials: "include", cache: "no-store" });
      if (res.ok) {
        const data = (await res.json()) as { live: boolean; entries: AgentFile[] };
        setLive(data.live);
        if (data.live) setEntries(data.entries);
      }
    } finally {
      setRefreshing(false);
    }
  }, [conversationId]);

  useEffect(() => setEntries((current) => (computer.files.length ? computer.files : current)), [computer.files]);
  useEffect(() => {
    void refresh();
  }, [refresh, computer.working]);

  async function open(path: string) {
    if (!conversationId) return;
    setView({ path, text: null, error: null, loading: true });
    try {
      const res = await fetch(`${ENGINE_BASE}/agent/${conversationId}/file?path=${encodeURIComponent(path)}`, { credentials: "include", cache: "no-store" });
      if (!res.ok) {
        const data = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
        setView({ path, text: null, error: data?.error?.message ?? "This file can't be opened right now.", loading: false });
        return;
      }
      setView({ path, text: await res.text(), error: null, loading: false });
    } catch {
      setView({ path, text: null, error: "This file can't be opened right now.", loading: false });
    }
  }

  const sorted = useMemo(() => [...entries].sort((a, b) => a.path.localeCompare(b.path)), [entries]);
  if (!sorted.length) return <Empty text="Files the agent creates in its sandbox show up here." />;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between border-b border-white/[0.07] px-3 py-2 text-xs text-white/45">
        <span>{live ? "Live from the sandbox" : "Last saved list (the sandbox is asleep)"}</span>
        <button type="button" onClick={() => void refresh()} className="rounded-md p-1 hover:bg-white/[0.06] hover:text-white" aria-label="Refresh files">
          <RefreshCw className={cn("size-3.5", refreshing && "animate-spin")} />
        </button>
      </div>
      <ul className={cn("scrollbar-thin overflow-y-auto py-1", view ? "max-h-[40%] border-b border-white/[0.07]" : "flex-1")}>
        {sorted.map((entry) => {
          const depth = entry.path.split("/").length - 1;
          const name = entry.path.split("/").pop();
          return (
            <li key={entry.path}>
              <button
                type="button"
                disabled={entry.dir}
                onClick={() => void open(entry.path)}
                className={cn(
                  "flex w-full items-center gap-2 py-1 pr-3 text-left text-[13px] disabled:cursor-default",
                  view?.path === entry.path ? "bg-white/[0.07] text-white" : "text-white/70 hover:bg-white/[0.04] hover:text-white",
                )}
                style={{ paddingLeft: 12 + depth * 14 }}
              >
                {entry.dir ? <Folder className="size-3.5 shrink-0 text-white/40" /> : <File className="size-3.5 shrink-0 text-white/40" />}
                <span className="min-w-0 flex-1 truncate font-mono">{name}</span>
                {!entry.dir && <span className="shrink-0 text-[11px] text-white/30">{formatBytes(entry.size)}</span>}
              </button>
            </li>
          );
        })}
      </ul>
      {view && (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center gap-2 px-3 py-2">
            <span className="min-w-0 flex-1 truncate font-mono text-xs text-white/70">{view.path}</span>
            {conversationId && view.text !== null && (
              <a
                href={`${ENGINE_BASE}/agent/${conversationId}/file?path=${encodeURIComponent(view.path)}&download=1`}
                className="rounded-md p-1.5 text-white/55 hover:bg-white/[0.06] hover:text-white"
                aria-label={`Download ${view.path}`}
              >
                <Download className="size-3.5" />
              </a>
            )}
            <button type="button" onClick={() => setView(null)} className="rounded-md p-1.5 text-white/55 hover:bg-white/[0.06] hover:text-white" aria-label="Close file">
              <X className="size-3.5" />
            </button>
          </div>
          <div className="scrollbar-thin theme-dark min-h-0 flex-1 overflow-auto bg-[#0e0e0d] px-4 py-3">
            {view.loading ? (
              <p className="flex items-center gap-2 text-xs text-white/45">
                <Loader2 className="size-3.5 animate-spin" /> Opening…
              </p>
            ) : view.error ? (
              <p className="text-sm text-amber">{view.error}</p>
            ) : (
              <pre className="font-mono text-[12.5px] leading-relaxed whitespace-pre text-white/80">{view.text}</pre>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="grid h-full place-items-center px-8 text-center text-sm text-white/40">{text}</p>;
}

/** The agent's computer: what it ran (Terminal), read or started (Browser) and made (Files). */
export function ComputerPanel({
  conversationId,
  computer,
  tab,
  onTab,
  onClose,
}: {
  conversationId: string | null;
  computer: ComputerState;
  tab: ComputerTab;
  onTab: (tab: ComputerTab) => void;
  onClose: () => void;
}) {
  return (
    <aside
      aria-label="Agent computer"
      className="fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-white/[0.07] bg-ink-900 shadow-float sm:w-[min(560px,92vw)] xl:static xl:z-auto xl:w-[min(520px,36vw)] xl:shrink-0 xl:shadow-none"
    >
      <div className="flex items-center gap-1 border-b border-white/[0.07] px-2 py-2">
        <div role="tablist" aria-label="Computer views" className="flex flex-1 gap-1">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              type="button"
              aria-selected={tab === t.id}
              onClick={() => onTab(t.id)}
              className={cn("rounded-md px-3 py-1.5 text-sm", tab === t.id ? "bg-white/[0.08] text-white" : "text-white/55 hover:text-white")}
            >
              {t.label}
              {t.id === "terminal" && computer.commands.length > 0 && <span className="ml-1.5 text-xs text-white/35">{computer.commands.length}</span>}
            </button>
          ))}
        </div>
        {computer.sandbox && (
          <span className="hidden items-center gap-1.5 px-2 text-xs text-white/45 sm:flex">
            <span className={cn("size-1.5 rounded-full", computer.working ? "animate-pulse bg-accent" : computer.sandbox === "e2b" ? "bg-mint" : "bg-amber")} />
            {SANDBOX_LABEL[computer.sandbox]}
          </span>
        )}
        <button type="button" onClick={onClose} className="rounded-md p-1.5 text-white/55 hover:bg-white/[0.06] hover:text-white" aria-label="Close the computer panel">
          <X className="size-4" />
        </button>
      </div>
      <div className="min-h-0 flex-1" role="tabpanel">
        {tab === "terminal" && <Terminal computer={computer} />}
        {tab === "browser" && <Browser computer={computer} />}
        {tab === "files" && <Files conversationId={conversationId} computer={computer} />}
      </div>
    </aside>
  );
}
