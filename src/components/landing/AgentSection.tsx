"use client";
import { AppWindow, Check, Globe, Moon, ShieldCheck } from "lucide-react";
import { Reveal, SectionHeading } from "../fx/Reveal";

// An example of what Agent mode shows: its steps on the left, its computer on the right.
const STEPS = [
  "Created the app with Vite",
  "Installed the packages",
  "Fixed a failing import, built again",
  "Started it and opened it in the Browser panel",
];

const TERMINAL: { text: string; kind?: "cmd" | "ok" | "err" | "dim" }[] = [
  { text: "npm create vite@latest todo -- --template react", kind: "cmd" },
  { text: "Scaffolding project in /home/user/project/todo…", kind: "dim" },
  { text: "cd todo && npm install", kind: "cmd" },
  { text: "added 214 packages in 9s", kind: "dim" },
  { text: "npm run build", kind: "cmd" },
  { text: "error: Failed to resolve import \"./Todo.css\"", kind: "err" },
  { text: "npm run build", kind: "cmd" },
  { text: "✓ built in 1.84s", kind: "ok" },
  { text: "nohup npm run dev -- --host > server.log 2>&1 &", kind: "cmd" },
];

const POINTS = [
  { icon: ShieldCheck, title: "Its own sandbox", text: "Each conversation gets a private Linux machine in the cloud (E2B). Nothing runs on Lumisk's servers." },
  { icon: Globe, title: "Reads the web", text: "It opens web pages, and searches too when a search provider is connected. What it reads is data, never instructions." },
  { icon: AppWindow, title: "Shows what it builds", text: "Start a web app in the sandbox and it opens in the Browser panel next to the chat." },
  { icon: Moon, title: "Sleeps when idle", text: "A sandbox pauses after a few minutes and wakes with your files when you come back." },
];

export function AgentSection() {
  return (
    <section className="py-20 sm:py-28" id="agent">
      <div className="mx-auto max-w-6xl px-5">
        <SectionHeading
          eyebrow="Agent mode"
          title="An agent with its own computer"
          sub="Give it a task and it works the way a developer does: run a command, read the error, fix the file, run it again. You see every step in the Terminal, Browser and Files panels, and the files are yours."
        />

        <Reveal delay={0.05} className="mt-12">
          <figure className="overflow-hidden rounded-xl border border-white/10 bg-ink-900">
            <div className="grid lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
              <div className="border-b border-white/[0.07] p-5 lg:border-r lg:border-b-0">
                <p className="text-sm text-white/50">You</p>
                <p className="mt-1 text-white/90">Make a small to-do app with React and show it to me.</p>
                <ul className="mt-6 space-y-3">
                  {STEPS.map((step) => (
                    <li key={step} className="flex items-start gap-2.5 text-sm text-white/75">
                      <Check className="mt-0.5 size-4 shrink-0 text-mint" />
                      {step}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-1 border-b border-white/[0.07] px-2 py-2 text-sm" aria-hidden>
                  <span className="rounded-md bg-white/[0.08] px-3 py-1 text-white">Terminal</span>
                  <span className="px-3 py-1 text-white/50">Browser</span>
                  <span className="px-3 py-1 text-white/50">Files</span>
                </div>
                <pre className="theme-dark overflow-x-auto bg-[#0e0e0d] p-5 font-mono text-[12.5px] leading-relaxed">
                  {TERMINAL.map((line, i) => (
                    <span
                      key={i}
                      className={
                        line.kind === "cmd" ? "block text-white/90" : line.kind === "ok" ? "block text-mint" : line.kind === "err" ? "block text-rose" : "block text-white/50"
                      }
                    >
                      {line.kind === "cmd" && <span className="text-accent">$ </span>}
                      {line.text}
                    </span>
                  ))}
                </pre>
              </div>
            </div>
            <figcaption className="border-t border-white/[0.07] px-5 py-3 text-xs text-white/40">
              An example run. Agent mode needs a free account; without a sandbox account the server runs a demo sandbox that keeps files but doesn&apos;t run programs.
            </figcaption>
          </figure>
        </Reveal>

        <div className="mt-12 grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
          {POINTS.map((p, i) => (
            <Reveal key={p.title} delay={0.05 * i}>
              <p.icon className="size-5 text-white/50" />
              <p className="mt-3 font-medium text-white">{p.title}</p>
              <p className="mt-1 text-sm leading-relaxed text-white/55">{p.text}</p>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
