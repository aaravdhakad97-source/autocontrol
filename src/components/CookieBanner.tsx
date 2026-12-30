"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Cookie } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

const KEY = "cookie-notice-v1";

/**
 * We only use essential cookies (the sign-in session). No analytics or ad cookies are set,
 * so this is a notice, not a consent wall. If you add analytics later, turn this into a
 * real opt-in and load those scripts only after consent.
 */
export function CookieBanner() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    try {
      setOpen(!localStorage.getItem(KEY));
    } catch {
      setOpen(false);
    }
  }, []);

  function close() {
    try {
      localStorage.setItem(KEY, new Date().toISOString());
    } catch {
      /* private mode */
    }
    setOpen(false);
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 24 }}
          transition={{ duration: 0.25, delay: 0.8 }}
          className="glass-strong fixed inset-x-4 bottom-4 z-[90] max-w-sm sm:right-auto rounded-xl p-4 text-sm text-white/80 shadow-2xl shadow-black/50"
          role="dialog"
          aria-label="Cookie notice"
        >
          <div className="flex items-start gap-3">
            <Cookie className="mt-0.5 size-5 shrink-0 text-amber" aria-hidden />
            <p className="leading-relaxed">
              We only use <strong className="text-white">essential cookies</strong> to keep you signed in. No tracking or ads.{" "}
              <Link href="/legal/cookies" className="text-accent underline underline-offset-2">
                Cookie policy
              </Link>
            </p>
          </div>
          <div className="mt-3 flex justify-end">
            <button onClick={close} className="rounded-lg bg-white/10 px-4 py-1.5 text-white hover:bg-white/15">
              Got it
            </button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
