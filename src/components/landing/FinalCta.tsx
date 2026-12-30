"use client";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { Reveal } from "../fx/Reveal";

export function FinalCta() {
  return (
    <section className="px-5 py-24 sm:py-28">
      <Reveal className="mx-auto max-w-6xl">
        <div className="flex flex-col gap-8 rounded-xl border border-white/10 bg-ink-900 p-8 sm:p-12 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-xl">
            <h2 className="font-display text-3xl font-medium tracking-tight text-white sm:text-[2.75rem] sm:leading-[1.1]">
              Start with 50 free credits.
            </h2>
            <p className="mt-4 text-lg text-white/65">
              Then 10 more every day. Bring your own API keys whenever you&apos;re ready.
            </p>
          </div>
          <div className="flex flex-col gap-3 sm:flex-row">
            <Link href="/signup" className="bg-brand inline-flex items-center justify-center gap-2 rounded-lg px-5 py-3 font-medium text-ink-950">
              Create a free account <ArrowRight className="size-4" />
            </Link>
            <Link href="/chat" className="inline-flex items-center justify-center rounded-lg border border-white/15 px-5 py-3 text-white/85 hover:border-white/30 hover:text-white">
              Open the app
            </Link>
          </div>
        </div>
      </Reveal>
    </section>
  );
}
