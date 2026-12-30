"use client";
import { motion } from "framer-motion";
import Link from "next/link";
import { cn, formatCredits } from "@/lib/format";
import type { User } from "@/lib/types";

function compact(n: number): string {
  if (n >= 10_000) return `${Math.round(n / 1000)}k`;
  if (n >= 1_000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

/** Credit ring for members; free-tries counter for guests. */
export function CreditRing({ user, className }: { user: User; className?: string }) {
  if (user.is_guest) {
    const left = user.trial_remaining ?? 0;
    return (
      <Link href="/signup" className={cn("inline-flex items-center gap-2 rounded-md border border-white/10 px-3 py-1.5 text-xs text-white/75 hover:border-accent/40", className)}>
        <span className="flex gap-0.5" aria-hidden>
          {[0, 1, 2].map((i) => (
            <span key={i} className={cn("size-1.5 rounded-full", i < left ? "bg-accent" : "bg-white/15")} />
          ))}
        </span>
        {left} free {left === 1 ? "try" : "tries"} left
      </Link>
    );
  }
  const ratio = Math.max(0, Math.min(1, user.credits / Math.max(1, user.allowance)));
  const color = ratio <= 0.2 ? "#fb7185" : ratio <= 0.5 ? "#fbbf24" : "#e9b44c";
  const r = 13;
  const c = 2 * Math.PI * r;
  return (
    <Link
      href="/settings#billing"
      className={cn("group inline-flex items-center gap-2 rounded-full border border-white/10 py-1 pr-3 pl-1 text-xs text-white/80 hover:border-white/20", className)}
      title={`${formatCredits(user.credits)} credits${user.plan_id === "free" ? " · +10 free every day" : ""}`}
    >
      <svg viewBox="0 0 32 32" className="size-7 -rotate-90" aria-hidden>
        <circle cx={16} cy={16} r={r} fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth={3} />
        <motion.circle
          cx={16}
          cy={16}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={3}
          strokeLinecap="round"
          strokeDasharray={c}
          initial={false}
          animate={{ strokeDashoffset: c * (1 - ratio) }}
          transition={{ duration: 0.8, ease: "easeOut" }}
        />
      </svg>
      <span className="font-mono text-white">{compact(user.credits)}</span>
      <span className="hidden text-white/45 sm:inline">credits</span>
    </Link>
  );
}
