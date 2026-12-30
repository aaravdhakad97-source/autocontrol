import Link from "next/link";
import { BRAND } from "@/lib/brand";
import { HeroDemo } from "./HeroDemo";
import { HeroPrompt } from "./HeroPrompt";
import { HeroShowcase } from "./HeroShowcase";

/** Left-aligned, plain words, and a message box that opens the real chat. See DESIGN.md. */
export function Hero() {
  return (
    <section className="relative pt-28 pb-16 sm:pt-36 sm:pb-24" id="top">
      <div className="mx-auto grid max-w-6xl items-center gap-14 px-5 xl:grid-cols-[minmax(0,1fr)_29rem] xl:gap-12">
        <div>
          <h1 className="max-w-3xl font-display text-[2.75rem] leading-[1.04] font-medium tracking-tight text-white sm:text-6xl lg:text-7xl xl:text-[3.5rem]">
            Say it, and
            <br />
            it gets done.
          </h1>
          <p className="mt-5 mb-8 max-w-2xl text-lg leading-relaxed text-white/70">
            {BRAND} builds the website, does the research, writes the email, and does jobs on your own computer. Just ask in your own words.
          </p>
          <HeroPrompt />
          <p className="mt-6 text-sm text-white/60">
            <Link href="/signup" className="text-accent underline-offset-2 hover:underline">
              Create a free account
            </Link>{" "}
            with 50 credits: enough for up to 50 answers or two websites. No card needed.
          </p>
        </div>
        <HeroShowcase />
      </div>
    </section>
  );
}

/** The same engine, answering right on the page, with the router's decisions showing. */
export function TryItHere() {
  return (
    <section id="demo" className="scroll-mt-24 py-12 sm:py-20">
      <div className="mx-auto max-w-6xl px-5">
        <h2 className="font-display text-3xl font-medium tracking-tight text-white sm:text-4xl">Try it right here</h2>
        <p className="mt-3 max-w-2xl text-lg leading-relaxed text-white/70">
          Ask something and watch the answer arrive, with the model that wrote it. This is the real engine, not a recording.
        </p>
        <div className="mt-6">
          <HeroDemo />
        </div>
      </div>
    </section>
  );
}
