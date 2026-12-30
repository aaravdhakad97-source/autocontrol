"use client";
/** Small shared pieces for the pages outside the chat: a switch, a text field style and a dialog. */
import { X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/format";

export function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

export const field =
  "mt-1.5 w-full rounded-lg border border-white/10 bg-ink-850 px-3 py-2.5 text-sm text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none";

export const primaryButton =
  "bg-brand inline-flex items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950 disabled:opacity-40";
export const quietButton =
  "inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-white/60 hover:bg-white/[0.06] hover:text-white disabled:opacity-40";

export function Switch({ on, label, disabled, onToggle }: { on: boolean; label: string; disabled?: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={onToggle}
      className={cn(
        "relative h-6 w-11 shrink-0 rounded-full border transition",
        on ? "border-accent/40 bg-accent/30" : "border-white/15 bg-white/[0.06]",
        disabled ? "cursor-not-allowed opacity-50" : "hover:brightness-110",
      )}
    >
      <span className={cn("absolute top-0.5 size-[18px] rounded-full bg-white shadow transition-all", on ? "left-[22px]" : "left-0.5")} />
    </button>
  );
}

/** A form in a dialog. Escape and the backdrop close it, unless it's busy. */
export function FormDialog({
  title,
  busy = false,
  onClose,
  onSubmit,
  children,
}: {
  title: string;
  busy?: boolean;
  onClose: () => void;
  onSubmit: () => void;
  children: React.ReactNode;
}) {
  const id = useId();
  const close = useRef(onClose);
  close.current = busy ? () => undefined : onClose;
  // Read while rendering: by the time effects run, the first field already has the focus.
  const [before] = useState(() => (typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null)));
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close.current();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, [before]);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4" onClick={() => close.current()}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
        className="glass-strong scrollbar-thin max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl p-6"
      >
        <div className="flex items-center justify-between">
          <h2 id={id} className="font-display text-2xl text-white">
            {title}
          </h2>
          <button type="button" onClick={() => close.current()} className="rounded-md p-1 text-white/50 hover:bg-white/10" aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        {children}
      </form>
    </div>
  );
}
