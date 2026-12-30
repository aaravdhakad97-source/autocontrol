"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { BRAND } from "@/lib/brand";
import { cn } from "@/lib/format";
import { SectionHeading } from "../fx/Reveal";

const FAQS: { q: string; a: React.ReactNode }[] = [
  {
    q: "What can it do on my computer?",
    a: "On a Windows computer you connect, it can open apps and websites, work with your files, type and click for you, and run commands. It can only do that after you connect that computer yourself, and you can pause or remove it at any time in Settings. What it reads or sees there goes to the AI model working on your request, and isn't saved in your chat history.",
  },
  {
    q: "What does a job cost in the end?",
    a: "Every answer shows the credits it took, and Settings shows what your last 30 days came to and how long your credits will last. There's nothing to pay beyond your plan or the packs you choose to buy.",
  },
  {
    q: "Is there anything it won't do?",
    a: (
      <>
        Yes. {BRAND} refuses illegal and abusive requests, and our{" "}
        <Link href="/legal/acceptable-use" className="text-accent underline">
          Acceptable Use Policy
        </Link>{" "}
        applies to everyone, on every plan.
      </>
    ),
  },
  {
    q: "Which AI models do you use?",
    a: "Whatever providers are connected: OpenAI, Anthropic, Google Gemini, Mistral, Groq, DeepSeek, xAI, Perplexity, OpenRouter, Together, Fireworks, Cerebras, and local models through Ollama. The Status page shows what's live right now.",
  },
  {
    q: "How does the router pick a model?",
    a: "It classifies your request (what kind of task, and how hard) and scores every available model: quality fit 50%, reliability 20%, speed 15%, cost 15%. Click “why?” under any answer to see the exact scores and the runner-ups.",
  },
  {
    q: "What happens when a model fails?",
    a: "Providers are health-checked continuously. If a model times out, hits a rate limit or errors, the engine retries with backoff or switches to the next best model — even in the middle of an answer — and tells you it did. You're never charged for failed attempts.",
  },
  {
    q: "How do credits work?",
    a: "A simple chat costs about 1 credit, code 2, research 3, an image 5 and a full multi-model website about 20. Prices follow the real cost of the models used. Failed requests are refunded automatically; if you stop an answer early you only pay for what was generated.",
  },
  {
    q: "Is my data used to train models?",
    a: "We don't train models on your conversations. Requests are processed by the model providers you're routed to, under their API terms. You can export or delete all your data at any time from Settings.",
  },
  {
    q: "Do I own what it builds?",
    a: "Yes. Copy the code or download any generated website as a ZIP and host it anywhere. Previews run inside a locked-down sandbox so generated code can't touch your account.",
  },
  {
    q: "Can I cancel anytime?",
    a: (
      <>
        Yes — manage or cancel your plan from Settings. See the{" "}
        <Link href="/legal/refunds" className="text-accent underline">
          refund policy
        </Link>{" "}
        for details.
      </>
    ),
  },
];

export function Faq() {
  const [open, setOpen] = useState<number | null>(0);
  return (
    <section id="faq" className="relative scroll-mt-24 py-20 sm:py-28">
      <div className="mx-auto max-w-3xl px-5">
        <SectionHeading eyebrow="FAQ" title="Questions, answered" />
        <div className="mt-12 divide-y divide-white/[0.07] rounded-xl border border-white/[0.08] bg-white/[0.02]">
          {FAQS.map((item, i) => {
            const isOpen = open === i;
            return (
              <div key={item.q}>
                <button
                  onClick={() => setOpen(isOpen ? null : i)}
                  className="flex w-full items-center justify-between gap-4 px-5 py-4 text-left sm:px-6"
                  aria-expanded={isOpen}
                >
                  <span className="font-medium text-white">{item.q}</span>
                  <Plus className={cn("size-5 shrink-0 text-white/50 transition-transform duration-200", isOpen && "rotate-45 text-accent")} />
                </button>
                <AnimatePresence initial={false}>
                  {isOpen && (
                    <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.22 }} className="overflow-hidden">
                      <div className="px-5 pb-5 text-[0.95rem] leading-relaxed text-white/60 sm:px-6">{item.a}</div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
