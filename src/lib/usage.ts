"use client";
import { useEffect, useState } from "react";
import { api } from "./api";

/** What the last 30 days brought (engine: numbers.member_summary). */
export interface UsageSummary {
  days: number;
  used: number;
  made: { websites: number; website_changes: number; pictures: number; jobs: number; research: number; answers: number };
  /** At this pace; null when it's too early to say or the credits don't run out. */
  days_left: number | null;
  /** Credits 30 days would take at this pace. */
  need: number | null;
  /** The smallest plan that covers it, when the current one doesn't. */
  fits: string | null;
}

export function useUsage(on: boolean, again: unknown = null): UsageSummary | null {
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  useEffect(() => {
    if (!on) return;
    let alive = true;
    api<UsageSummary>("/billing/usage")
      .then((u) => alive && setUsage(u))
      .catch(() => undefined); // an extra: the page works without it
    return () => {
      alive = false;
    };
  }, [on, again]);
  return usage;
}

const MADE: [keyof UsageSummary["made"], string, string][] = [
  ["answers", "answer", "answers"],
  ["websites", "website", "websites"],
  ["website_changes", "website change", "website changes"],
  ["jobs", "job done by the agent", "jobs done by the agent"],
  ["research", "research report", "research reports"],
  ["pictures", "picture", "pictures"],
];

/** Only what there is: "12 answers", "1 website". */
export function madeList(usage: UsageSummary): { count: number; label: string }[] {
  return MADE.filter(([key]) => usage.made[key] > 0).map(([key, one, many]) => ({ count: usage.made[key], label: usage.made[key] === 1 ? one : many }));
}
