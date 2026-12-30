"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Activity, BookOpen, CreditCard, Home, MessageSquare, Plus, Search, Settings, Shield } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/format";
import type { Conversation, User } from "@/lib/types";
import { SLASH_COMMANDS } from "./modes";

export interface PaletteAction {
  id: string;
  label: string;
  hint?: string;
  icon: React.ComponentType<{ className?: string }>;
  group: string;
  disabled?: boolean;
  run: () => void;
}

export function CommandPalette({
  open,
  onClose,
  user,
  conversations,
  onNewChat,
  onMode,
  onOpenConversation,
  navigate,
}: {
  open: boolean;
  onClose: () => void;
  user: User | null;
  conversations: Conversation[];
  onNewChat: () => void;
  onMode: (mode: string) => void;
  onOpenConversation: (id: string) => void;
  navigate: (href: string) => void;
}) {
  const [q, setQ] = useState("");
  const [index, setIndex] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  const actions = useMemo<PaletteAction[]>(() => {
    const list: PaletteAction[] = [
      { id: "new", label: "New chat", icon: Plus, group: "Actions", run: onNewChat },
      ...SLASH_COMMANDS.map((c) => ({
        id: c.cmd,
        label: c.cmd,
        hint: c.text,
        icon: c.icon,
        group: "Modes",
        run: () => onMode(c.mode),
      })),
      { id: "home", label: "Home page", icon: Home, group: "Go to", run: () => navigate("/") },
      { id: "pricing", label: "Pricing & credits", icon: CreditCard, group: "Go to", run: () => navigate("/pricing") },
      { id: "settings", label: "Settings", icon: Settings, group: "Go to", run: () => navigate("/settings") },
      { id: "status", label: "System status", icon: Activity, group: "Go to", run: () => navigate("/status") },
      { id: "docs", label: "Docs", icon: BookOpen, group: "Go to", run: () => navigate("/docs") },
    ];
    if (user?.is_admin) list.push({ id: "admin", label: "Admin dashboard", icon: Shield, group: "Go to", run: () => navigate("/admin") });
    for (const c of conversations.slice(0, 8)) {
      list.push({ id: `c-${c.id}`, label: c.title, icon: MessageSquare, group: "Recent chats", run: () => onOpenConversation(c.id) });
    }
    return list;
  }, [conversations, navigate, onMode, onNewChat, onOpenConversation, user?.is_admin]);

  const filtered = useMemo(() => {
    const term = q.trim().toLowerCase();
    if (!term) return actions;
    return actions.filter((a) => `${a.label} ${a.hint ?? ""} ${a.group}`.toLowerCase().includes(term));
  }, [actions, q]);

  useEffect(() => {
    if (open) {
      setQ("");
      setIndex(0);
      requestAnimationFrame(() => input.current?.focus());
    }
  }, [open]);

  useEffect(() => setIndex(0), [q]);

  function run(action?: PaletteAction) {
    if (!action || action.disabled) return;
    onClose();
    action.run();
  }

  let lastGroup = "";
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-[75] flex items-start justify-center bg-black/55 p-4 pt-[12vh] backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose}>
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label="Command palette"
            className="glass-strong w-full max-w-xl overflow-hidden rounded-xl shadow-2xl"
            initial={{ y: -10, scale: 0.98 }}
            animate={{ y: 0, scale: 1 }}
            exit={{ y: -10, scale: 0.98 }}
            transition={{ duration: 0.15 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-3 border-b border-white/10 px-4 py-3">
              <Search className="size-4 text-white/40" />
              <input
                ref={input}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "ArrowDown") {
                    e.preventDefault();
                    setIndex((i) => Math.min(filtered.length - 1, i + 1));
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    setIndex((i) => Math.max(0, i - 1));
                  } else if (e.key === "Enter") {
                    e.preventDefault();
                    run(filtered[index]);
                  } else if (e.key === "Escape") {
                    onClose();
                  }
                }}
                placeholder="Type a command or search…"
                className="flex-1 bg-transparent text-[0.95rem] text-white placeholder:text-white/35 focus:outline-none"
                aria-label="Command"
              />
              <kbd className="rounded border border-white/10 px-1.5 font-mono text-[10px] text-white/40">Esc</kbd>
            </div>
            <div className="scrollbar-thin max-h-[50vh] overflow-y-auto p-1.5" role="listbox">
              {filtered.length === 0 && <p className="px-3 py-6 text-center text-sm text-white/40">Nothing found.</p>}
              {filtered.map((a, i) => {
                const header = a.group !== lastGroup ? a.group : null;
                lastGroup = a.group;
                return (
                  <div key={a.id}>
                    {header && <p className="px-3 pt-2 pb-1 text-[10.5px] font-medium uppercase tracking-wider text-white/30">{header}</p>}
                    <button
                      role="option"
                      aria-selected={i === index}
                      disabled={a.disabled}
                      onMouseEnter={() => setIndex(i)}
                      onClick={() => run(a)}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm disabled:opacity-40",
                        i === index ? "bg-white/10 text-white" : "text-white/70",
                      )}
                    >
                      <a.icon className="size-4 shrink-0 text-accent" />
                      <span className={cn("truncate", a.group === "Modes" && "font-mono")}>{a.label}</span>
                      {a.hint && <span className="truncate text-white/40">{a.hint}</span>}
                    </button>
                  </div>
                );
              })}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
