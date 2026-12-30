"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Menu, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { cn } from "@/lib/format";
import { useSession } from "@/lib/session";
import { Logo } from "../brand/Logo";

const LINKS = [
  { href: "/#computer", label: "On your computer" },
  { href: "/#capabilities", label: "What it does" },
  { href: "/#how", label: "How it works" },
  { href: "/pricing", label: "Pricing" },
  { href: "/docs", label: "Docs" },
];

export function Navbar() {
  const { user } = useSession();
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);
  const member = user && !user.is_guest;
  // Members are sent from "/" to their chat, so their links to the front page's sections say so.
  const links = member ? LINKS.map((l) => ({ ...l, href: l.href.replace("/#", "/?home#") })) : LINKS;

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header className={cn("fixed inset-x-0 top-0 z-50 transition-all duration-300", scrolled ? "py-2" : "py-4")}>
      <nav
        className={cn(
          "mx-auto flex max-w-6xl items-center gap-6 rounded-xl px-4 py-2.5 transition-all duration-300 sm:px-5",
          scrolled ? "glass-strong mx-3 shadow-xl shadow-black/30 sm:mx-auto" : "bg-transparent",
        )}
        aria-label="Main"
      >
        <Logo />
        <div className="hidden flex-1 items-center justify-center gap-1 md:flex">
          {links.map((l) => (
            <Link key={l.href} href={l.href} className="rounded-lg px-3 py-1.5 text-sm text-white/65 transition hover:bg-white/5 hover:text-white">
              {l.label}
            </Link>
          ))}
        </div>
        <div className="ml-auto hidden items-center gap-2 md:flex">
          {member ? (
            <Link href="/chat" className="bg-brand rounded-lg px-4 py-2 text-sm font-medium text-ink-950 shadow-lg transition hover:brightness-110">
              Open app
            </Link>
          ) : (
            <>
              <Link href="/login" className="rounded-lg px-4 py-2 text-sm text-white/75 hover:text-white">
                Sign in
              </Link>
              <Link href="/signup" className="bg-brand rounded-lg px-4 py-2 text-sm font-medium text-ink-950 shadow-lg transition hover:brightness-110">
                Start free
              </Link>
            </>
          )}
        </div>
        <button className="ml-auto rounded-lg p-2 text-white/80 md:hidden" onClick={() => setOpen((v) => !v)} aria-label={open ? "Close menu" : "Open menu"} aria-expanded={open}>
          {open ? <X className="size-5" /> : <Menu className="size-5" />}
        </button>
      </nav>
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            className="glass-strong mx-3 mt-2 rounded-xl p-3 md:hidden"
          >
            {links.map((l) => (
              <Link key={l.href} href={l.href} onClick={() => setOpen(false)} className="block rounded-lg px-3 py-2.5 text-white/80 hover:bg-white/5">
                {l.label}
              </Link>
            ))}
            <div className="mt-2 grid grid-cols-2 gap-2">
              {member ? (
                <Link href="/chat" className="bg-brand col-span-2 rounded-xl px-4 py-2.5 text-center font-medium text-ink-950">
                  Open app
                </Link>
              ) : (
                <>
                  <Link href="/login" className="rounded-xl border border-white/10 px-4 py-2.5 text-center text-white/85">
                    Sign in
                  </Link>
                  <Link href="/signup" className="bg-brand rounded-xl px-4 py-2.5 text-center font-medium text-ink-950">
                    Start free
                  </Link>
                </>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </header>
  );
}
