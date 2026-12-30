"use client";
/** A new chat: a greeting above the composer, and starting points under it that open into real examples. */
import { Code2, FolderClosed, Ghost, Globe, GraduationCap, ImageIcon, Monitor, PenLine, SquareTerminal, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { cn } from "@/lib/format";
import type { User } from "@/lib/types";
import { LogoMark } from "../brand/Logo";
import type { ModeId } from "./modes";

/** A few lines per part of the day; one is picked per visit so the page doesn't always say the same. */
function greetings(hour: number, name: string, isNew: boolean): string[] {
  const you = name ? `, ${name}` : "";
  if (hour < 5) return [`Up late${you}?`, `Still going${you}?`];
  if (hour < 12) return [`Good morning${you}`, `Morning${you}. What's first?`, `What's on today${you}?`];
  if (hour < 18) return [`Good afternoon${you}`, `What are we making${you}?`, isNew ? `What's first${you}?` : `Where were we${you}?`];
  return [`Good evening${you}`, `What's on your mind${you}?`, `Evening${you}. What's next?`];
}

export function Greeting({
  user,
  loaded = true,
  temporary = false,
  project,
  onLeaveProject,
}: {
  user: User | null;
  /** False until we know who is here: hold the line back so it doesn't change under the reader. */
  loaded?: boolean;
  temporary?: boolean;
  project?: { name: string } | null;
  onLeaveProject?: () => void;
}) {
  const name = user && !user.is_guest ? (user.name || user.email?.split("@")[0] || "").split(" ")[0] : "";
  // Picked in the browser: the server doesn't know the visitor's hour.
  const [seed, setSeed] = useState<number | null>(null);
  useEffect(() => setSeed(Math.random()), []);
  const isNew = !user?.created_at || Date.now() - Date.parse(user.created_at) < 86_400_000;
  const lines = greetings(new Date().getHours(), name, isNew);
  const ready = loaded && seed !== null;
  const line = temporary ? "Temporary chat" : ready ? lines[Math.floor(seed * lines.length)] : "";

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-7 text-center">
      {user && !user.is_guest && user.plan_id === "free" && !project && !temporary && (
        <p className="mb-8 inline-flex items-center gap-1.5 rounded-lg bg-white/[0.05] px-3 py-1.5 text-sm text-white/60">
          Free plan <span aria-hidden>·</span>
          <Link href="/pricing" className="text-white/85 underline underline-offset-2 hover:text-white">
            Upgrade
          </Link>
        </p>
      )}
      {project && (
        <span className="mb-5 inline-flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.03] px-3 py-1.5 text-sm text-white/75">
          <FolderClosed className="size-4 text-white/50" />
          New chat in <span className="font-medium text-white">{project.name}</span>
          {onLeaveProject && (
            <button onClick={onLeaveProject} className="rounded p-0.5 text-white/45 hover:bg-white/10 hover:text-white" aria-label="Start this chat outside the project">
              <X className="size-3.5" />
            </button>
          )}
        </span>
      )}
      <h1
        className={cn(
          "flex min-h-10 items-center justify-center gap-3 font-display text-3xl font-normal tracking-tight text-white transition-opacity duration-200 sm:min-h-[3.2rem] sm:text-[2.6rem]",
          ready ? "opacity-100" : "opacity-0",
        )}
      >
        {temporary ? <Ghost className="size-7 shrink-0 text-white/60 sm:size-8" /> : <LogoMark className="size-8 shrink-0 sm:size-9" />}
        <span suppressHydrationWarning>{line}</span>
      </h1>
      {temporary && (
        <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-white/60">
          This chat won&apos;t appear in your history. It&apos;s deleted when you leave it, or within a day.
        </p>
      )}
    </div>
  );
}

interface Starter {
  icon: typeof Code2;
  label: string;
  mode: ModeId;
  examples: string[];
}

const STARTERS: Starter[] = [
  {
    icon: PenLine,
    label: "Write",
    mode: "document",
    examples: [
      "Write a polite email asking my landlord to fix the heating this week",
      "Turn my rough notes into a one-page project proposal",
      "Write a cover letter for a junior designer role, warm but not gushing",
      "Help me say no to a meeting without sounding rude",
    ],
  },
  {
    icon: GraduationCap,
    label: "Learn",
    mode: "chat",
    examples: [
      "Explain how interest rates affect house prices, with a simple example",
      "Quiz me on the causes of the First World War, one question at a time",
      "Teach me the basics of music theory in ten short lessons",
      "What should I understand before I start learning calculus?",
    ],
  },
  {
    icon: Code2,
    label: "Code",
    mode: "code",
    examples: [
      "Write a Python script that renames photos by the date they were taken",
      "Explain this error and show me the smallest fix: ",
      "Design a database for a library that lends books and games",
      "Write tests for a function that parses dates in three formats",
    ],
  },
  {
    icon: Globe,
    label: "Website",
    mode: "website",
    examples: [
      "Build a website for a small bakery that sells out by noon, with today's menu and opening hours",
      "Build a portfolio for an architectural photographer, dark and quiet",
      "Build a landing page for a running club with routes, times and a sign-up form",
      "Build a site for a mountain guesthouse with rooms, prices and a seasonal calendar",
    ],
  },
  {
    icon: ImageIcon,
    label: "Image",
    mode: "image",
    examples: [
      "A lighthouse in heavy fog at dawn, oil painting",
      "A cutaway drawing of a tiny apartment inside a teapot",
      "A poster for a jazz night, two colors, bold shapes",
    ],
  },
  {
    icon: Monitor,
    label: "My computer",
    mode: "auto",
    examples: [
      "Open YouTube and search for lo-fi music",
      "Make a folder called Trip in my Documents and put a packing list in it",
      "List the ten biggest files in my Downloads folder",
      "Find three laptops under ₹50,000 in my browser and compare them",
    ],
  },
  {
    icon: SquareTerminal,
    label: "Agent",
    mode: "agent",
    examples: [
      "Write a command-line to-do app in Python, then test it",
      "Make a CSV of sample sales data and chart it month by month",
      "Read the page I paste next and save its key points to a file",
    ],
  },
];

export function Starters({ onPick, member }: { onPick: (prompt: string, mode: ModeId) => void; member: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  const shown = STARTERS.filter((s) => member || (s.mode !== "agent" && s.label !== "My computer"));
  const current = shown.find((s) => s.label === open);
  return (
    <div
      className="mx-auto w-full max-w-3xl px-4 pt-3"
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(null);
      }}
    >
      {current ? (
        <div className="rounded-xl border border-white/10 bg-ink-900">
          <div className="flex items-center gap-2 border-b border-white/[0.07] px-3 py-2 text-sm text-white/70">
            <current.icon className="size-4 text-white/50" />
            {current.label}
            <button onClick={() => setOpen(null)} className="ml-auto rounded-md p-1 text-white/50 hover:bg-white/10 hover:text-white" aria-label="Close examples">
              <X className="size-4" />
            </button>
          </div>
          <ul className="p-1">
            {current.examples.map((example) => (
              <li key={example}>
                <button
                  onClick={() => {
                    onPick(example, current.mode);
                    setOpen(null);
                  }}
                  className="w-full rounded-lg px-3 py-2 text-left text-sm text-white/80 hover:bg-white/[0.05] hover:text-white"
                >
                  {example}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="flex flex-wrap justify-center gap-2">
          {shown.map((s) => (
            <button
              key={s.label}
              onClick={() => setOpen(s.label)}
              aria-haspopup="true"
              className="inline-flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.02] px-3 py-1.5 text-sm text-white/75 hover:border-white/20 hover:bg-white/[0.05] hover:text-white"
            >
              <s.icon className="size-4 text-white/50" />
              {s.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
