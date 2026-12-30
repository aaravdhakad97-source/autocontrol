"use client";
/** For a new member: three things worth trying first, ticked off as they happen. Gone when done or closed. */
import { ArrowRight, Check, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/format";
import type { User } from "@/lib/types";
import { useUsage } from "@/lib/usage";
import type { ModeId } from "./modes";

const CLOSED_KEY = "lumisk-first-steps-closed";
const NEW_FOR_MS = 14 * 86_400_000;

export function FirstSteps({ user, onPick }: { user: User; onPick: (prompt: string, mode: ModeId) => void }) {
  const [closed, setClosed] = useState(true);
  const [computer, setComputer] = useState<boolean | null>(null);
  const fresh = Boolean(user.created_at) && Date.now() - Date.parse(user.created_at ?? "") < NEW_FOR_MS && !user.needs_verification;
  const usage = useUsage(fresh);

  useEffect(() => {
    if (!fresh) return;
    try {
      setClosed(localStorage.getItem(CLOSED_KEY) === user.id);
    } catch {
      setClosed(false);
    }
    api<{ devices: unknown[] }>("/devices")
      .then((r) => setComputer(r.devices.length > 0))
      .catch(() => setComputer(false));
  }, [fresh, user.id]);

  if (!fresh || closed || !usage || computer === null) return null;
  const made = usage.made;
  const steps = [
    {
      label: "Ask it something you need today",
      done: made.answers + made.research > 0,
      go: () => onPick("Plan my week: I have two exams, a family dinner on Friday and I want to exercise three times", "auto"),
    },
    {
      label: "Build a website from one sentence",
      done: made.websites > 0,
      go: () => onPick("Build a website for a small bakery that sells out by noon, with today's menu and opening hours", "website"),
    },
    { label: "Let it do things on your computer", done: computer, href: "/settings#devices" },
  ];
  if (steps.every((s) => s.done)) return null;

  const close = () => {
    setClosed(true);
    try {
      localStorage.setItem(CLOSED_KEY, user.id);
    } catch {
      /* storage is blocked: it comes back next time */
    }
  };

  return (
    <section aria-label="First things to try" className="mx-auto mt-8 w-full max-w-md px-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm text-white/60">First things to try</h2>
        <button onClick={close} className="rounded-md p-1.5 text-white/50 hover:bg-white/10 hover:text-white" aria-label="Hide first things to try">
          <X className="size-4" />
        </button>
      </div>
      <ul className="mt-1 divide-y divide-white/[0.07] border-y border-white/[0.07]">
        {steps.map((step) => {
          const inside = (
            <>
              <span className={cn("grid size-5 shrink-0 place-items-center rounded-full border", step.done ? "border-mint/50 text-mint" : "border-white/25")}>
                {step.done && <Check className="size-3" aria-hidden />}
              </span>
              <span className={cn("flex-1", step.done ? "text-white/50" : "text-white/85")}>
                {step.label}
                {step.done && <span className="sr-only"> (done)</span>}
              </span>
              {!step.done && <ArrowRight className="size-4 text-white/40" aria-hidden />}
            </>
          );
          const row = "flex w-full items-center gap-3 py-2.5 text-left text-sm";
          return (
            <li key={step.label}>
              {step.done ? (
                <div className={row}>{inside}</div>
              ) : step.href ? (
                <Link href={step.href} className={cn(row, "hover:text-white")}>
                  {inside}
                </Link>
              ) : (
                <button onClick={step.go} className={row}>
                  {inside}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
