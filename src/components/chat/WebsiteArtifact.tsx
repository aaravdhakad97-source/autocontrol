"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Code2, Download, ExternalLink, Globe, Laptop, Maximize2, Minimize2, Smartphone, Tablet, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/format";
import { CopyButton } from "./CodeBlock";

/** Generated sites run in an opaque-origin sandbox: scripts work, but they can't read our cookies,
 * storage or DOM (no allow-same-origin), and can't navigate this page. */
const SANDBOX = "allow-scripts allow-forms allow-popups allow-modals";

export function SitePreview({ html, title }: { html: string; title: string }) {
  return (
    <iframe
      title={title}
      sandbox={SANDBOX}
      srcDoc={html}
      referrerPolicy="no-referrer"
      className="h-full w-full border-0 bg-white"
    />
  );
}

/** Split a website answer into the summary, the HTML (possibly still streaming) and anything after. */
export function splitSite(content: string): { before: string; html: string | null; after: string; complete: boolean } {
  const start = content.search(/```html[^\n]*\n/i);
  if (start < 0) return { before: content, html: null, after: "", complete: false };
  const bodyStart = content.indexOf("\n", start) + 1;
  const end = content.indexOf("```", bodyStart);
  if (end < 0) return { before: content.slice(0, start), html: content.slice(bodyStart), after: "", complete: false };
  return { before: content.slice(0, start), html: content.slice(bodyStart, end).trimEnd(), after: content.slice(end + 3), complete: true };
}

function openInNewTab(html: string, title: string) {
  const win = window.open("", "_blank");
  if (!win) return;
  // A wrapper page we control, with the generated site inside the same sandbox as the preview.
  win.document.title = title;
  win.document.body.style.margin = "0";
  win.document.body.style.background = "#fff";
  const frame = win.document.createElement("iframe");
  frame.setAttribute("sandbox", SANDBOX);
  frame.setAttribute("referrerpolicy", "no-referrer");
  frame.style.cssText = "position:fixed;inset:0;width:100%;height:100%;border:0";
  frame.srcdoc = html;
  win.document.body.appendChild(frame);
}

const DEVICES = [
  { id: "desktop", icon: Laptop, width: "100%", label: "Desktop" },
  { id: "tablet", icon: Tablet, width: "768px", label: "Tablet" },
  { id: "mobile", icon: Smartphone, width: "390px", label: "Mobile" },
] as const;

const EDIT_IDEAS = ["Switch to a dark theme", "Add a pricing section", "Make the hero more bold", "Add a contact form"];

export function WebsiteArtifact({
  html,
  title,
  streaming,
  issues,
  downloadUrl,
  onEdit,
}: {
  html: string;
  title: string;
  streaming: boolean;
  issues?: string[];
  downloadUrl?: string | null;
  onEdit?: (instruction: string) => void;
}) {
  const [device, setDevice] = useState<(typeof DEVICES)[number]["id"]>("desktop");
  const [view, setView] = useState<"preview" | "code">("preview");
  const [full, setFull] = useState(false);
  const tailRef = useRef<HTMLPreElement>(null);
  const lines = useMemo(() => html.split("\n"), [html]);
  const width = DEVICES.find((d) => d.id === device)?.width ?? "100%";

  useEffect(() => {
    if (streaming && tailRef.current) tailRef.current.scrollTop = tailRef.current.scrollHeight;
  }, [streaming, html]);

  useEffect(() => {
    if (!full) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setFull(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [full]);

  if (streaming) {
    return (
      <div className="theme-dark my-3 overflow-hidden rounded-xl border border-white/10 bg-[#0e0e0d]">
        <div className="flex items-center gap-2 border-b border-white/[0.06] px-4 py-2.5 text-sm">
          <span className="relative flex size-2.5">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-accent/70" />
            <span className="relative inline-flex size-2.5 rounded-full bg-accent" />
          </span>
          <span className="font-medium text-white">Building your site…</span>
          <span className="ml-auto font-mono text-xs text-white/40">
            {lines.length} lines · {(html.length / 1024).toFixed(1)} KB
          </span>
        </div>
        <pre ref={tailRef} className="scrollbar-thin h-56 overflow-hidden px-4 py-3 font-mono text-[11.5px] leading-[1.6] text-white/65">
          {lines.slice(-60).join("\n")}
          <span className="animate-caret ml-0.5 inline-block h-3.5 w-1.5 translate-y-0.5 bg-accent" />
        </pre>
      </div>
    );
  }

  const frame = (
    <div className="flex h-full justify-center overflow-auto bg-ink-800 p-0">
      <motion.div layout className="h-full bg-white shadow-2xl" style={{ width, maxWidth: "100%" }} transition={{ duration: 0.25 }}>
        <SitePreview html={html} title={`${title} preview`} />
      </motion.div>
    </div>
  );

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-white/10 bg-ink-900/80">
      <div className="flex flex-wrap items-center gap-2 border-b border-white/[0.06] px-3 py-2">
        <div className="flex min-w-0 items-center gap-2 pr-2">
          <Globe className="size-4 shrink-0 text-accent" />
          <span className="truncate text-sm font-medium text-white">{title}</span>
        </div>
        <div className="ml-auto flex items-center gap-1 rounded-lg bg-white/[0.04] p-0.5">
          <button
            onClick={() => setView("preview")}
            className={cn("rounded-md px-2.5 py-1 text-xs", view === "preview" ? "bg-white/10 text-white" : "text-white/50 hover:text-white")}
          >
            Preview
          </button>
          <button
            onClick={() => setView("code")}
            className={cn("inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs", view === "code" ? "bg-white/10 text-white" : "text-white/50 hover:text-white")}
          >
            <Code2 className="size-3.5" /> Code
          </button>
        </div>
        {view === "preview" && (
          <div className="hidden items-center gap-0.5 sm:flex">
            {DEVICES.map((d) => (
              <button
                key={d.id}
                onClick={() => setDevice(d.id)}
                className={cn("rounded-md p-1.5", device === d.id ? "bg-white/10 text-white" : "text-white/45 hover:text-white")}
                aria-label={d.label}
                title={d.label}
              >
                <d.icon className="size-4" />
              </button>
            ))}
          </div>
        )}
        <div className="flex items-center gap-0.5">
          <CopyButton text={html} label="Copy" />
          {downloadUrl && (
            <a href={downloadUrl} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-white/55 hover:bg-white/10 hover:text-white" download>
              <Download className="size-3.5" /> ZIP
            </a>
          )}
          <button onClick={() => openInNewTab(html, title)} className="rounded-md p-1.5 text-white/55 hover:bg-white/10 hover:text-white" title="Open in new tab" aria-label="Open in new tab">
            <ExternalLink className="size-4" />
          </button>
          <button onClick={() => setFull(true)} className="rounded-md p-1.5 text-white/55 hover:bg-white/10 hover:text-white" title="Full screen" aria-label="Full screen">
            <Maximize2 className="size-4" />
          </button>
        </div>
      </div>

      {view === "preview" ? (
        <div className="h-[460px]">{frame}</div>
      ) : (
        <pre className="theme-dark scrollbar-thin h-[460px] overflow-auto bg-[#0e0e0d] p-4 font-mono text-[12px] leading-relaxed text-white/80">{html}</pre>
      )}

      {(issues?.length || onEdit) && (
        <div className="space-y-2 border-t border-white/[0.06] px-3 py-2.5">
          {issues && issues.length > 0 && (
            <p className="flex items-start gap-1.5 text-xs text-amber/90">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
              <span>Automatic check: {issues.join(" · ")}</span>
            </p>
          )}
          {onEdit && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="mr-1 text-xs text-white/40">Edit it:</span>
              {EDIT_IDEAS.map((idea) => (
                <button
                  key={idea}
                  onClick={() => onEdit(idea)}
                  className="rounded-md border border-white/10 bg-white/[0.03] px-2.5 py-1 text-xs text-white/70 transition hover:border-accent/50 hover:text-white"
                >
                  {idea}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <AnimatePresence>
        {full && (
          <motion.div
            className="fixed inset-0 z-[80] flex flex-col bg-ink-950/95 backdrop-blur"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            role="dialog"
            aria-label={`${title} full screen`}
          >
            <div className="flex items-center gap-2 border-b border-white/10 px-4 py-2.5">
              <span className="truncate text-sm font-medium text-white">{title}</span>
              <div className="ml-auto flex items-center gap-0.5">
                {DEVICES.map((d) => (
                  <button
                    key={d.id}
                    onClick={() => setDevice(d.id)}
                    className={cn("rounded-md p-1.5", device === d.id ? "bg-white/10 text-white" : "text-white/45 hover:text-white")}
                    aria-label={d.label}
                  >
                    <d.icon className="size-4" />
                  </button>
                ))}
                <button onClick={() => setFull(false)} className="ml-2 rounded-md p-1.5 text-white/70 hover:bg-white/10 hover:text-white" aria-label="Exit full screen">
                  <Minimize2 className="size-4" />
                </button>
              </div>
            </div>
            <div className="min-h-0 flex-1">{frame}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
