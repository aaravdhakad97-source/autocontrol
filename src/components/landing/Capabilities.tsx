"use client";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Code2, Columns3, Globe, ImageIcon, MessageSquare, Search } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { useEffect, useState } from "react";
import { cn } from "@/lib/format";
import { SectionHeading } from "../fx/Reveal";
import homestay from "./made/manali-homestay.webp";

/* ------------------------------------------------------------------ demos --
 * Small illustrations of each mode. The website one is a real result; the others are examples, not recordings. */

function useTicker(steps: number, ms: number) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setTick((t) => (t + 1) % steps), ms);
    return () => window.clearInterval(id);
  }, [steps, ms]);
  return tick;
}

function Typed({ text, speed = 22 }: { text: string; speed?: number }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    setN(0);
    const id = window.setInterval(() => setN((v) => (v >= text.length ? v : v + 2)), speed);
    return () => window.clearInterval(id);
  }, [text, speed]);
  return (
    <>
      {text.slice(0, n)}
      {n < text.length && <span className="animate-caret ml-px inline-block h-3.5 w-1.5 translate-y-0.5 bg-accent" />}
    </>
  );
}

function ChatDemo() {
  const tick = useTicker(2, 6000);
  const q = tick === 0 ? "Plan a 3-day trip to Lisbon on a budget" : "Rewrite this email so it sounds friendlier";
  const a =
    tick === 0
      ? "Day 1 — Alfama & the castle at sunset. Day 2 — Belém by tram 15, pastéis included. Day 3 — Sintra day trip by train (€5 return)…"
      : "Hi Sam! Thanks so much for the quick turnaround — I really appreciate it. Could we push the call to Thursday?…";
  return (
    <div className="space-y-3 p-5">
      <div className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-md bg-white/[0.07] px-3.5 py-2 text-sm text-white">{q}</div>
      <div className="flex items-center gap-2 text-[11px] text-white/45">
        <span className="size-1.5 rounded-full bg-accent" /> Routed to a fast chat model
      </div>
      <div key={tick} className="max-w-[90%] text-sm leading-relaxed text-white/80">
        <Typed text={a} />
      </div>
    </div>
  );
}

function WebsiteDemo() {
  return (
    <figure className="p-5">
      <p className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-md bg-white/[0.07] px-3.5 py-2 text-sm text-white">
        i have a small homestay in manali with 4 rooms, mountain view, home cooked food. need a site that looks premium so guests book direct
      </p>
      <div className="mt-3 overflow-hidden rounded-lg border border-white/10">
        <Image src={homestay} alt="The site Lumisk built: a dark green page with the headline Four rooms. Himalayan mornings. Home-cooked evenings, beside a photo of a wooden hut below snowy peaks" unoptimized className="h-auto w-full" />
      </div>
      <figcaption className="mt-2 text-[11px] text-white/45">A real result from that one message, unedited. Photos: StockSnap, CC0.</figcaption>
    </figure>
  );
}
function CodeDemo() {
  const tick = useTicker(2, 6500);
  const code =
    tick === 0
      ? "def dedupe(items):\n    seen = set()\n    out = []\n    for x in items:\n        if x not in seen:\n            seen.add(x)\n            out.append(x)\n    return out"
      : "export function debounce(fn, ms = 300) {\n  let t;\n  return (...args) => {\n    clearTimeout(t);\n    t = setTimeout(() => fn(...args), ms);\n  };\n}";
  return (
    <div className="p-5">
      <div className="mb-2 flex items-center gap-2 text-[11px] text-white/45">
        <span className="size-1.5 rounded-full bg-accent" /> Routed to a strong coding model · checked by a second model
      </div>
      <pre key={tick} className="theme-dark min-h-[170px] rounded-xl border border-white/10 bg-[#1a1918] p-4 font-mono text-[12.5px] leading-relaxed text-[#dcd8cf]">
        <Typed text={code} speed={18} />
      </pre>
    </div>
  );
}

function ImageDemo() {
  const tick = useTicker(4, 1400);
  const steps = ["Picked the image model that fits", "Generating…", "Saved to your chat and your Library"];
  return (
    <div className="space-y-4 p-5">
      <div className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-md bg-white/[0.07] px-3.5 py-2 text-sm text-white">
        A lighthouse in heavy fog at dawn, oil painting
      </div>
      <ol className="space-y-2">
        {steps.map((step, i) => (
          <li key={step} className={cn("flex items-center gap-2.5 text-sm transition-colors duration-300", i < tick ? "text-white/80" : "text-white/30")}>
            <span className={cn("grid size-5 place-items-center rounded-full border text-[10px]", i < tick ? "border-mint/50 text-mint" : "border-white/15")}>
              {i < tick ? "✓" : i + 1}
            </span>
            {step}
          </li>
        ))}
      </ol>
      <p className="text-[11px] text-white/45">If that model is busy, the next image model takes over.</p>
    </div>
  );
}
function ResearchDemo() {
  const tick = useTicker(4, 1300);
  const sources = ["Primary source", "Peer-reviewed study", "Official documentation"];
  return (
    <div className="space-y-3 p-5">
      <div className="text-sm text-white/80">What changed in the latest web accessibility guidelines?</div>
      <ul className="space-y-1.5">
        {sources.map((s, i) => (
          <motion.li key={s} initial={false} animate={{ opacity: i < tick ? 1 : 0.15, x: i < tick ? 0 : -6 }} className="flex items-center gap-2 text-xs text-white/60">
            <span className="grid size-5 place-items-center rounded-md bg-white/10 font-mono text-[10px] text-accent">{i + 1}</span>
            {s}
          </motion.li>
        ))}
      </ul>
      <div className="text-[11px] text-white/40">Answers cite where facts come from; claims it can&apos;t source are flagged.</div>
    </div>
  );
}

function CompareDemo() {
  return (
    <div className="grid grid-cols-2 gap-3 p-5">
      {["Model A", "Model B"].map((name, i) => (
        <div key={name} className="rounded-xl border border-white/10 bg-white/[0.02] p-3">
          <div className="mb-2 flex items-center justify-between text-[11px]">
            <span className="text-white">{name}</span>
            <span className="font-mono text-white/35">{i === 0 ? "1.1s" : "2.4s"}</span>
          </div>
          <div className="text-xs leading-relaxed text-white/65">
            <Typed text={i === 0 ? "Short and punchy: Focusly, Tidal, Nudge." : "Three ideas with reasons: 1) Flowstate — evokes deep work…"} speed={i === 0 ? 30 : 45} />
          </div>
        </div>
      ))}
    </div>
  );
}

const TABS = [
  { id: "chat", icon: MessageSquare, title: "Chat", mode: "chat", demo: ChatDemo, text: "Everyday questions go to fast, efficient models; tricky ones go to the strongest reasoner you have connected.", bullets: ["Markdown, tables and code", "Attach text files", "Prompt enhancer"] },
  { id: "website", icon: Globe, title: "Website builder", mode: "website", demo: WebsiteDemo, text: "A team of models plans, writes, designs and codes a complete page, with a live, sandboxed preview you can edit by chatting.", bullets: ["Desktop / tablet / mobile preview", "Edit with plain words", "Download as ZIP"] },
  { id: "code", icon: Code2, title: "Code", mode: "code", demo: CodeDemo, text: "Code and debugging go to the best coding model. Hard problems are double-checked by a different model.", bullets: ["Copy-ready code blocks", "Debug from stack traces", "Second-opinion verification"] },
  { id: "image", icon: ImageIcon, title: "Images", mode: "image", demo: ImageDemo, text: "Describe an image and it's routed to the image model you've connected, with failover if one is busy.", bullets: ["Saved to your chat", "Simple prompts work", "More image models plug in anytime"] },
  { id: "research", icon: Search, title: "Research", mode: "research", demo: ResearchDemo, text: "Research questions prefer models with web search, and answers are asked to cite their sources.", bullets: ["Search-capable models first", "Sources and caveats", "Verification on hard questions"] },
  { id: "compare", icon: Columns3, title: "Compare", mode: "compare", demo: CompareDemo, text: "Ask once, see two or three models answer side by side with their timings, and keep the best one.", bullets: ["Parallel streaming lanes", "Real latency per model", "Great for picking favorites"] },
] as const;

export function Capabilities() {
  const [active, setActive] = useState<(typeof TABS)[number]["id"]>("website");
  const tab = TABS.find((t) => t.id === active) ?? TABS[0];
  const Demo = tab.demo;
  return (
    <section id="capabilities" className="relative scroll-mt-24 py-20 sm:py-28">
      <div className="mx-auto max-w-6xl px-5">
        <SectionHeading
          eyebrow="One app, every job"
          title="One place for the whole job"
          sub="Just type what you need. Lumisk works out what kind of job it is and gets on with it."
        />
        <div className="mt-12 flex flex-wrap justify-center gap-2" role="tablist" aria-label="Capabilities">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={t.id === active}
              onClick={() => setActive(t.id)}
              className={cn(
                "inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-sm transition",
                t.id === active ? "border-accent/40 bg-accent/10 text-white" : "border-white/10 text-white/60 hover:text-white",
              )}
            >
              <t.icon className="size-4" />
              {t.title}
            </button>
          ))}
        </div>
        <div className="mt-8 grid items-center gap-8 lg:grid-cols-[1fr_1.2fr]">
          <AnimatePresence mode="wait">
            <motion.div key={tab.id} initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 12 }} transition={{ duration: 0.25 }}>
              <h3 className="font-display text-2xl font-semibold text-white sm:text-3xl">{tab.title}</h3>
              <p className="mt-3 leading-relaxed text-white/60">{tab.text}</p>
              <ul className="mt-5 space-y-2">
                {tab.bullets.map((b) => (
                  <li key={b} className="flex items-center gap-2 text-sm text-white/75">
                    <span className="size-1.5 rounded-full bg-accent" /> {b}
                  </li>
                ))}
              </ul>
              <Link href={`/chat?mode=${tab.mode}`} className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline">
                Try {tab.title.toLowerCase()} <ArrowRight className="size-4" />
              </Link>
            </motion.div>
          </AnimatePresence>
          <div className="min-h-[280px] overflow-hidden rounded-xl border border-white/10 bg-ink-850">
            <AnimatePresence mode="wait">
              <motion.div key={tab.id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.25 }}>
                <Demo />
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </section>
  );
}
