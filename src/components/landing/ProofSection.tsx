"use client";
import { Activity, Cpu, Gauge, MessageSquareQuote } from "lucide-react";
import Link from "next/link";
import { formatCredits } from "@/lib/format";
import { Reveal, SectionHeading } from "../fx/Reveal";
import { useEngineStats } from "./useEngineInfo";

/** Real numbers only. Testimonials stay as clearly marked placeholders until real users give permission. */
export function ProofSection() {
  const stats = useEngineStats();
  const tiles = [
    { icon: Activity, label: "Tasks completed", value: stats ? formatCredits(stats.tasks_total) : "—" },
    { icon: Activity, label: "Tasks in the last 24h", value: stats ? formatCredits(stats.tasks_24h) : "—" },
    { icon: Cpu, label: "Models connected", value: stats ? formatCredits(stats.models_connected) : "—" },
    { icon: Gauge, label: "Avg routing decision", value: stats?.avg_routing_ms != null ? `${stats.avg_routing_ms} ms` : "—" },
  ];
  return (
    <section className="relative py-24 sm:py-28">
      <div className="mx-auto max-w-6xl px-5">
        <SectionHeading eyebrow="Live, not made up" title="Real numbers, straight from the engine" sub="These update from the live database. We don't publish invented stats or testimonials." />
        <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {tiles.map((t, i) => (
            <Reveal key={t.label} delay={i * 0.06}>
              <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-5">
                <t.icon className="size-5 text-accent" />
                <p className="mt-4 font-display text-3xl font-semibold text-white">{t.value}</p>
                <p className="mt-1 text-sm text-white/50">{t.label}</p>
              </div>
            </Reveal>
          ))}
        </div>
        <Reveal className="mt-6">
          <div className="flex flex-col items-start gap-4 rounded-xl border border-dashed border-white/15 p-6 sm:flex-row sm:items-center">
            <MessageSquareQuote className="size-8 shrink-0 text-white/25" />
            <div className="flex-1">
              <p className="font-mono text-[11px] uppercase tracking-wider text-amber/80">Placeholder · testimonials</p>
              <p className="mt-1 text-white/60">
                Real quotes from real users go here, only with their permission. Until then this space stays honest and empty.
              </p>
            </div>
            <Link href="/status" className="shrink-0 text-sm text-accent hover:underline">
              See live system status →
            </Link>
          </div>
        </Reveal>
      </div>
    </section>
  );
}
