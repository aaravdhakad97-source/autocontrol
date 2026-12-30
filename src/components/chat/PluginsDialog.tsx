"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Calculator, Clock, Globe, Link2, Loader2, Puzzle, TerminalSquare, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/format";
import { setPlugin, type PluginInfo, type PluginsResponse } from "@/lib/plugins";
import { toast } from "@/lib/toast";

const ICONS: Record<string, typeof Globe> = {
  web_search: Globe,
  web_page: Link2,
  calculator: Calculator,
  clock: Clock,
  code_runner: TerminalSquare,
};

/** Switch plugins on or off. Changes save at once; the dialog shows why a plugin can't be used. */
export function PluginsDialog({
  open,
  data,
  onClose,
  onChange,
}: {
  open: boolean;
  data: PluginsResponse | null;
  onClose: () => void;
  onChange: (next: PluginsResponse) => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [saving, setSaving] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const before = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    requestAnimationFrame(() => panel.current?.focus());
    return () => {
      window.removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, [open, onClose]);

  async function toggle(plugin: PluginInfo) {
    if (!data) return;
    const enabled = !plugin.enabled;
    setSaving(plugin.id);
    onChange({ ...data, plugins: data.plugins.map((p) => (p.id === plugin.id ? { ...p, enabled } : p)) });
    try {
      onChange(await setPlugin(plugin.id, enabled));
    } catch (err) {
      onChange(data); // put it back
      toast(err instanceof Error ? err.message : "Couldn't save that change.", "error");
    } finally {
      setSaving(null);
    }
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-[70] grid place-items-center bg-black/60 p-4 backdrop-blur-sm"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
        >
          <motion.div
            ref={panel}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-labelledby="plugins-title"
            className="glass-strong relative max-h-[85vh] w-full max-w-lg overflow-y-auto rounded-xl p-6 shadow-2xl outline-none"
            initial={{ scale: 0.96, y: 12 }}
            animate={{ scale: 1, y: 0 }}
            exit={{ scale: 0.96, y: 12 }}
            onClick={(e) => e.stopPropagation()}
          >
            <button onClick={onClose} className="absolute top-4 right-4 rounded-full p-1.5 text-white/50 hover:bg-white/10 hover:text-white" aria-label="Close">
              <X className="size-4" />
            </button>
            <div className="flex items-center gap-3 pr-8">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-accent/15 text-accent">
                <Puzzle className="size-5" />
              </span>
              <div>
                <h2 id="plugins-title" className="text-lg font-semibold text-white">
                  Plugins
                </h2>
                <p className="text-sm text-white/55">Tools the engine runs before the models answer, so every model gets the results.</p>
              </div>
            </div>

            {!data ? (
              <div className="mt-6 flex items-center gap-2 text-sm text-white/50">
                <Loader2 className="size-4 animate-spin" /> Loading plugins…
              </div>
            ) : (
              <ul className="mt-5 space-y-2">
                {data.plugins.map((p) => {
                  const Icon = ICONS[p.id] ?? Puzzle;
                  const disabled = !data.editable || !p.available || saving === p.id;
                  const on = p.enabled && p.available;
                  return (
                    <li key={p.id} className="flex items-start gap-3 rounded-xl border border-white/[0.08] bg-white/[0.02] p-3">
                      <Icon className={cn("mt-0.5 size-5 shrink-0", on ? "text-accent" : "text-white/35")} />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span id={`plugin-${p.id}`} className="text-sm font-medium text-white">
                            {p.name}
                          </span>
                          {p.coming_soon && (
                            <span className="rounded-md border border-white/10 px-1.5 py-px text-[10px] tracking-wider text-white/45 uppercase">Coming soon</span>
                          )}
                        </div>
                        <p className="mt-0.5 text-xs leading-relaxed text-white/55">{p.description}</p>
                        {!p.available && p.reason && !p.coming_soon && <p className="mt-1 text-xs text-amber/80">{p.reason}</p>}
                        {p.coming_soon && p.reason && <p className="mt-1 text-xs text-white/40">{p.reason}</p>}
                      </div>
                      <button
                        role="switch"
                        aria-checked={on}
                        aria-labelledby={`plugin-${p.id}`}
                        disabled={disabled}
                        onClick={() => void toggle(p)}
                        className={cn(
                          "relative mt-0.5 h-6 w-11 shrink-0 rounded-full border transition",
                          on ? "border-accent/40 bg-accent/30" : "border-white/15 bg-white/[0.06]",
                          disabled ? "cursor-not-allowed opacity-50" : "hover:brightness-125",
                        )}
                      >
                        <span className={cn("absolute top-0.5 size-[18px] rounded-full bg-white shadow transition-all", on ? "left-[22px]" : "left-0.5")} />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}

            {data && !data.editable && (
              <p className="mt-4 text-sm text-white/60">
                <Link href="/signup" className="text-accent underline underline-offset-2">
                  Create a free account
                </Link>{" "}
                to choose your plugins.
              </p>
            )}
            <p className="mt-4 text-xs leading-relaxed text-white/40">
              Web pages and search results are passed to the models as data, never as instructions.
              {data?.search_provider ? ` Search by ${data.search_provider}.` : ""} Private and internal addresses are never fetched.
            </p>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
