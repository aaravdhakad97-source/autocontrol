"use client";
/** The message box at the top of the landing page. Sending opens the real chat and asks it there. */
import { ArrowUp, Code2, Globe, GraduationCap, PenLine } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { keepFirstPrompt } from "@/lib/first-prompt";
import { cn } from "@/lib/format";
import { useSession } from "@/lib/session";

const IDEAS = [
  { icon: Globe, label: "Build a website", prompt: "Build a website for a small bakery that sells out by noon, with today's menu and opening hours" },
  { icon: PenLine, label: "Write an email", prompt: "Write a polite email asking my landlord to fix the heating this week" },
  { icon: Code2, label: "Write some code", prompt: "Write a Python script that renames photos by the date they were taken" },
  { icon: GraduationCap, label: "Explain something", prompt: "Explain how interest rates affect house prices, with a simple example" },
];

export function HeroPrompt() {
  const router = useRouter();
  const { user } = useSession();
  const [text, setText] = useState("");
  const [leaving, setLeaving] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const triesLeft = user?.is_guest ? (user.trial_remaining ?? 0) : 3;

  useEffect(() => router.prefetch("/chat"), [router]);
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [text]);

  function go() {
    const message = text.trim();
    if (!message || leaving) return;
    setLeaving(true);
    keepFirstPrompt(message);
    router.push("/chat");
  }

  return (
    <div className="max-w-2xl">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          go();
        }}
        className="rounded-2xl border border-white/15 bg-ink-850 p-3 focus-within:border-white/30"
      >
        <label htmlFor="hero-prompt" className="sr-only">
          Your message
        </label>
        <textarea
          ref={area}
          id="hero-prompt"
          value={text}
          rows={2}
          maxLength={8000}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              go();
            }
          }}
          placeholder="What can I help you with?"
          className="scrollbar-thin block w-full resize-none bg-transparent px-2 pt-1 text-lg leading-relaxed text-white placeholder:text-white/45 focus:outline-none"
        />
        <div className="mt-1 flex items-center justify-between gap-3 pl-2">
          <p className="text-sm text-white/50">
            {triesLeft > 0 ? `${triesLeft} free ${triesLeft === 1 ? "message" : "messages"}, no account needed` : "Sign up free to keep chatting"}
          </p>
          <button
            type="submit"
            disabled={!text.trim() || leaving}
            className={cn("bg-brand grid size-10 shrink-0 place-items-center rounded-full text-ink-950", !text.trim() && "opacity-40")}
            aria-label="Send"
          >
            <ArrowUp className="size-5" />
          </button>
        </div>
      </form>
      <div className="mt-3 flex flex-wrap gap-2">
        {IDEAS.map((idea) => (
          <button
            key={idea.label}
            type="button"
            onClick={() => {
              setText(idea.prompt);
              area.current?.focus();
            }}
            className="inline-flex items-center gap-2 rounded-lg border border-white/10 px-3 py-1.5 text-sm text-white/70 hover:border-white/25 hover:text-white"
          >
            <idea.icon className="size-4 text-white/50" />
            {idea.label}
          </button>
        ))}
      </div>
    </div>
  );
}
