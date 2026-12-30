"use client";
/**
 * The hero's LIVE demo: a real request to the engine as a guest (3 free tries, no signup).
 * The robot patrols the top edge of the card, listens while you type, jumps when you send,
 * thinks while the router decides, types on its holo-keyboard while tokens stream, swaps
 * its plug on failover, celebrates when done and dozes off after 20 seconds of quiet.
 */
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ArrowRight, ArrowUp, Square } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ROBOT } from "@/lib/brand";
import { cn } from "@/lib/format";
import { applyBalance, refreshSession, useSession } from "@/lib/session";
import { useChatEngine } from "@/lib/useChatEngine";
import { MessageView } from "../chat/MessageView";
import { useLiveRobot } from "../chat/Thinking";
import { Robot, type RobotState } from "../robot/Robot";
import { useIdle, useKonami, useTransientState } from "../robot/hooks";

const EXAMPLES = [
  { label: "Build a landing page", prompt: "Build a landing page for a cozy coffee shop called Ember & Oak" },
  { label: "Explain like I'm 10", prompt: "Explain how the internet works like I'm 10" },
  { label: "Write code", prompt: "Write a Python function that removes duplicates from a list but keeps the order" },
  { label: "Compare models", prompt: "/compare Give me 3 creative names for a productivity app" },
];

const ROBOT_SIZE = 64;

export function HeroDemo() {
  const { user } = useSession();
  const [input, setInput] = useState("");
  const [trialOver, setTrialOver] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  // The robot's one-shot animations are triggered from stream callbacks, so keep play() in a ref.
  const playRef = useRef<(state: RobotState, ms?: number) => void>(() => undefined);
  const engine = useChatEngine(null, {
    onMeta: (data) => setConversationId(data.conversation_id),
    onDone: (info) => {
      applyBalance(info.balance, info.trial_remaining);
      playRef.current("success", 1300);
    },
    onError: () => playRef.current("error", 1200),
    onBlocked: (info) => {
      if (info.code === "trial_over") setTrialOver(true);
      playRef.current("error", 1200);
    },
  });
  const { messages, busy, send, stop } = engine;
  const live = messages.at(-1)?.live;
  const liveRobot = useLiveRobot(busy ? live : undefined);
  const idle = useIdle(20_000);
  const reduced = useReducedMotion();
  const [typing, setTyping] = useState(false);
  const [walking, setWalking] = useState(false);

  // Patrol along the top edge of the card.
  const cardRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const xRef = useRef(24);
  const [width, setWidth] = useState(600);
  const [x, setX] = useState(24);
  const [travel, setTravel] = useState(0);
  const [flip, setFlip] = useState(false);

  const base: RobotState = busy ? liveRobot.state : idle ? "sleep" : typing ? "listen" : walking ? "walk" : "idle";
  const robot = useTransientState<RobotState>(base);
  playRef.current = robot.play;
  useKonami(() => robot.play("dance", 4000));

  useEffect(() => {
    const el = cardRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (busy || typing || idle || reduced) return;
    const id = window.setInterval(() => {
      const current = xRef.current;
      const max = Math.max(24, width - ROBOT_SIZE - 24);
      const next = Math.round(24 + Math.random() * (max - 24));
      if (Math.abs(next - current) < 40) return;
      xRef.current = next;
      setFlip(next < current);
      setTravel(Math.abs(next - current));
      setWalking(true);
      setX(next);
    }, 5200);
    return () => window.clearInterval(id);
  }, [busy, typing, idle, reduced, width]);

  useEffect(() => {
    if (!typing) return;
    const id = window.setTimeout(() => setTyping(false), 1400);
    return () => window.clearTimeout(id);
  }, [typing, input]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [messages]);

  const trialsLeft = user?.is_guest ? (user.trial_remaining ?? 0) : user ? null : 3;
  const member = user && !user.is_guest;

  function submit(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    setInput("");
    setTyping(false);
    robot.play("jump", 750);
    void send({ message }).finally(() => void refreshSession());
  }

  return (
    <div className="relative w-full max-w-3xl pt-[72px]">
      {/* robot on the card's top edge */}
      <motion.div
        className="absolute top-[6px] z-10"
        style={{ left: 0 }}
        animate={{ x }}
        transition={{ duration: reduced ? 0 : Math.min(3.2, 0.6 + travel / 260), ease: "easeInOut" }}
        onAnimationComplete={() => setWalking(false)}
      >
        <AnimatePresence>
          {idle && !busy && (
            <motion.span
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="absolute -top-6 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md bg-white/10 px-2 py-0.5 text-[10px] text-white/60"
            >
              {ROBOT} is napping — say hi!
            </motion.span>
          )}
        </AnimatePresence>
        <Robot
          state={robot.state}
          nonce={robot.nonce + liveRobot.nonce}
          size={ROBOT_SIZE}
          flip={flip && robot.state === "walk"}
          onClick={() => robot.play(Math.random() > 0.5 ? "spin" : "jump", 850)}
          label={`${ROBOT}, the assistant robot. Click me!`}
        />
      </motion.div>

      <div ref={cardRef} className="border-gradient relative overflow-hidden rounded-xl shadow-2xl">
        <div className="flex items-center gap-2 border-b border-white/[0.06] px-4 py-2.5">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-mint/60" />
            <span className="relative inline-flex size-2 rounded-full bg-mint" />
          </span>
          <span className="text-xs font-medium text-white/80">Live demo · real engine</span>
          <span className="ml-auto text-xs text-white/45">
            {member ? (
              <Link href="/chat" className="text-accent hover:underline">
                Open the full app →
              </Link>
            ) : trialsLeft !== null ? (
              `${trialsLeft} free ${trialsLeft === 1 ? "try" : "tries"} left · no signup`
            ) : null}
          </span>
        </div>

        <div ref={scrollRef} className="scrollbar-thin max-h-[420px] min-h-[180px] space-y-4 overflow-y-auto px-4 py-4">
          {messages.length === 0 ? (
            <div className="flex min-h-[150px] flex-col items-center justify-center text-center">
              <p className="text-lg text-white">Ask anything. Watch the router pick the right model.</p>
              <p className="mt-1 text-sm text-white/45">Your request is classified, scored against every connected model, and streamed back live.</p>
            </div>
          ) : (
            messages.map((m, i) => (
              <MessageView
                key={m.id}
                message={m}
                isLast={i === messages.length - 1}
                compact
                actions={{ onUpgrade: () => (window.location.href = "/signup"), onRetry: () => submit(messages[i - 1]?.content ?? "") }}
              />
            ))
          )}
          {trialOver && (
            <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="rounded-xl border border-accent/30 bg-accent/10 p-4 text-sm">
              <p className="font-medium text-white">You&apos;ve used your free tries.</p>
              <p className="mt-1 text-white/65">Create a free account to get 50 credits plus 10 more every day — no card needed.</p>
              <Link href="/signup" className="bg-brand mt-3 inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium text-ink-950">
                Create free account <ArrowRight className="size-4" />
              </Link>
            </motion.div>
          )}
        </div>

        {messages.length === 0 && (
          <div className="flex flex-wrap gap-2 px-4 pb-3">
            {EXAMPLES.map((ex) => (
              <button
                key={ex.label}
                onClick={() => submit(ex.prompt)}
                className="rounded-md border border-white/10 bg-white/[0.03] px-3 py-1.5 text-xs text-white/70 transition hover:border-accent/40 hover:text-white"
              >
                {ex.label}
              </button>
            ))}
          </div>
        )}

        <form
          className="flex items-end gap-2 border-t border-white/[0.06] p-3"
          onSubmit={(e) => {
            e.preventDefault();
            submit(input);
          }}
        >
          <label htmlFor="hero-input" className="sr-only">
            Message
          </label>
          <textarea
            id="hero-input"
            value={input}
            rows={1}
            maxLength={8000}
            onChange={(e) => {
              setInput(e.target.value);
              setTyping(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit(input);
              }
            }}
            placeholder={trialOver ? "Sign up free to keep chatting…" : "Ask anything, or try /website…"}
            disabled={trialOver}
            className="scrollbar-thin max-h-32 min-h-[44px] flex-1 resize-none rounded-xl bg-white/[0.04] px-4 py-2.5 text-[0.95rem] text-white placeholder:text-white/35 focus:bg-white/[0.06] focus:outline-none disabled:opacity-50"
          />
          {busy ? (
            <button type="button" onClick={() => void stop()} className="grid size-11 shrink-0 place-items-center rounded-full bg-white/10 text-white hover:bg-white/15" aria-label="Stop">
              <Square className="size-4 fill-current" />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim() || trialOver}
              className={cn(
                "bg-brand grid size-11 shrink-0 place-items-center rounded-full text-ink-950 transition",
                input.trim() ? " hover:brightness-110" : "opacity-40",
              )}
              aria-label="Send"
            >
              <ArrowUp className="size-5" />
            </button>
          )}
        </form>
      </div>
      {conversationId && !trialOver && (
        <p className="mt-3 text-center text-xs text-white/45">
          <Link href={`/chat/${conversationId}`} className="hover:text-white">
            Continue this conversation in the full app →
          </Link>
        </p>
      )}
    </div>
  );
}
