"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Eye, EyeOff, Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { startCheckout } from "@/lib/billing";
import { BRAND, ROBOT } from "@/lib/brand";
import { safeNext } from "@/lib/safeNext";
import { sessionStore } from "@/lib/session";
import { toast } from "@/lib/toast";
import type { User } from "@/lib/types";
import { Logo } from "../brand/Logo";
import { Aurora } from "../fx/Aurora";
import { Robot, type RobotState } from "../robot/Robot";
import { Turnstile, TURNSTILE_SITE_KEY, type TurnstileHandle } from "./Turnstile";
import { rememberDevLink, type VerificationResult } from "./verify";

const GOOGLE_ERRORS: Record<string, string> = {
  google_off: "Google sign-in isn't set up on this server yet. Use your email instead.",
  google_cancelled: "Google sign-in was cancelled.",
  google_failed: "Google sign-in didn't work. Please try again.",
  google_unverified: "That Google account's email isn't verified.",
  signup_blocked: "We couldn't create an account from this network right now. Try again later.",
};

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="size-4" aria-hidden>
      <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5a5.6 5.6 0 0 1-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.7z" />
      <path fill="#34A853" d="M12 24c3.2 0 6-1.1 7.9-2.9l-3.9-3c-1.1.7-2.4 1.2-4 1.2-3.1 0-5.7-2.1-6.6-4.9H1.4v3.1A12 12 0 0 0 12 24z" />
      <path fill="#FBBC05" d="M5.4 14.4a7.2 7.2 0 0 1 0-4.7V6.6h-4a12 12 0 0 0 0 10.9l4-3.1z" />
      <path fill="#EA4335" d="M12 4.8c1.7 0 3.3.6 4.5 1.8l3.4-3.4A12 12 0 0 0 1.4 6.6l4 3.1C6.3 6.9 8.9 4.8 12 4.8z" />
    </svg>
  );
}

/** Continue with Google, or get a one-time sign-in link by email (no password). */
function Passwordless({ email, next }: { email: string; next: string | null }) {
  const params = useSearchParams();
  const [google, setGoogle] = useState(false);
  const [sending, setSending] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [devLink, setDevLink] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const error = params.get("error");

  useEffect(() => {
    api<{ google: boolean }>("/auth/providers")
      .then((res) => setGoogle(res.google))
      .catch(() => setGoogle(false));
  }, []);

  async function sendLink() {
    setProblem(null);
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) {
      setProblem("Type your email address below first.");
      return;
    }
    setSending(true);
    try {
      const res = await api<{ sent: boolean; dev_url: string | null }>("/auth/email-link", { json: { email: email.trim(), next } });
      setSentTo(email.trim());
      setDevLink(res.dev_url);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Couldn't send the link.");
    } finally {
      setSending(false);
    }
  }

  const target = safeNext(next);
  return (
    <div className="mt-6 space-y-2">
      {error && GOOGLE_ERRORS[error] && <p className="rounded-lg border border-amber/30 bg-amber/[0.06] px-3 py-2 text-sm text-amber">{GOOGLE_ERRORS[error]}</p>}
      {google && (
        <a
          href={`/api/engine/auth/google/start?next=${encodeURIComponent(target)}`}
          className="flex w-full items-center justify-center gap-2.5 rounded-lg border border-white/15 bg-ink-850 px-4 py-2.5 text-sm font-medium text-white hover:border-white/30"
        >
          <GoogleMark /> Continue with Google
        </a>
      )}
      {sentTo ? (
        <div className="rounded-lg border border-mint/30 bg-mint/[0.06] px-3 py-2.5 text-sm text-white/85">
          Check <span className="font-medium">{sentTo}</span> for a sign-in link. It works once, for 15 minutes.
          {devLink && (
            <a href={devLink} className="mt-1.5 block break-all text-accent underline">
              Development: open the sign-in link
            </a>
          )}
        </div>
      ) : (
        <button
          type="button"
          onClick={() => void sendLink()}
          disabled={sending}
          className="flex w-full items-center justify-center gap-2 rounded-lg border border-white/15 px-4 py-2.5 text-sm text-white/85 hover:border-white/30 disabled:opacity-50"
        >
          {sending && <Loader2 className="size-4 animate-spin" />} Email me a sign-in link
        </button>
      )}
      {problem && <p className="text-sm text-rose">{problem}</p>}
      <div className="flex items-center gap-3 pt-2 text-xs text-white/40">
        <span className="h-px flex-1 bg-white/10" /> or use a password <span className="h-px flex-1 bg-white/10" />
      </div>
    </div>
  );
}

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [referral, setReferral] = useState("");
  const [agree, setAgree] = useState(false);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [robot, setRobot] = useState<RobotState>("wave");
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const captcha = useRef<TurnstileHandle>(null);
  const signup = mode === "signup";

  useEffect(() => {
    const ref = params.get("ref");
    if (ref) setReferral(ref.slice(0, 16));
    const t = window.setTimeout(() => setRobot("idle"), 1800);
    return () => window.clearTimeout(t);
  }, [params]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (signup && !agree) {
      setError("Please accept the Terms and Privacy Policy to continue.");
      return;
    }
    if (signup && TURNSTILE_SITE_KEY && !captchaToken) {
      setError("Please complete the quick check above the button.");
      return;
    }
    setBusy(true);
    setRobot("think");
    try {
      const res = await api<{ user: User; verification?: VerificationResult | null }>(signup ? "/auth/signup" : "/auth/login", {
        json: signup
          ? { email, password, name: name || null, referral: referral || null, turnstile_token: captchaToken }
          : { email, password },
      });
      sessionStore.set({ user: res.user, loaded: true });
      setRobot("success");
      if (signup && res.user.needs_verification) {
        rememberDevLink(res.verification?.dev_url ?? null);
        toast(`Account created. Open the link we emailed to ${res.user.email} to get your free credits.`, "success");
      } else {
        toast(signup ? `Welcome to ${BRAND}! ${res.user.credits} credits are ready.` : "Welcome back!", "success");
      }
      const plan = params.get("plan");
      if (signup && plan && plan !== "free") {
        await startCheckout({ plan_id: plan, interval: params.get("interval") === "year" ? "year" : "month" }).catch(() => router.push("/pricing"));
        return;
      }
      router.push(safeNext(params.get("next")));
    } catch (err) {
      setRobot("error");
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
      captcha.current?.reset(); // a Turnstile token works once
      window.setTimeout(() => setRobot("idle"), 1400);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative flex min-h-dvh items-center justify-center overflow-hidden px-4 py-16">
      <Aurora />
      <div className="relative w-full max-w-md">
        <div className="mb-6 flex justify-center">
          <Logo />
        </div>
        <div className="glass-strong rounded-xl p-6 shadow-2xl sm:p-8">
          <div className="flex items-center gap-4">
            <Robot state={robot} size={64} label={`${ROBOT} greeting you`} />
            <div>
              <h1 className="font-display text-2xl font-semibold text-white">{signup ? "Create your account" : "Welcome back"}</h1>
              <p className="mt-1 text-sm text-white/55">{signup ? "50 free credits, plus 10 more every day." : `Sign in to continue with ${BRAND}.`}</p>
            </div>
          </div>

          <Passwordless email={email} next={params.get("next")} />

          <form onSubmit={submit} className="mt-4 space-y-4" noValidate>
            {signup && (
              <div>
                <label htmlFor="name" className="mb-1.5 block text-sm text-white/70">
                  Name <span className="text-white/35">(optional)</span>
                </label>
                <input
                  id="name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={80}
                  autoComplete="name"
                  onFocus={() => setRobot("listen")}
                  className="w-full rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-2.5 text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
                />
              </div>
            )}
            <div>
              <label htmlFor="email" className="mb-1.5 block text-sm text-white/70">
                Email
              </label>
              <input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                maxLength={320}
                autoComplete="email"
                onFocus={() => setRobot("listen")}
                className="w-full rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-2.5 text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
                placeholder="you@example.com"
              />
            </div>
            <div>
              <label htmlFor="password" className="mb-1.5 block text-sm text-white/70">
                Password
              </label>
              <div className="relative">
                <input
                  id="password"
                  type={show ? "text" : "password"}
                  required
                  minLength={signup ? 8 : undefined}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  maxLength={200}
                  autoComplete={signup ? "new-password" : "current-password"}
                  onFocus={() => setRobot("sleep")}
                  onBlur={() => setRobot("idle")}
                  className="w-full rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-2.5 pr-11 text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
                  placeholder={signup ? "At least 8 characters" : ""}
                />
                <button type="button" onClick={() => setShow((v) => !v)} className="absolute top-1/2 right-2 -translate-y-1/2 rounded-lg p-1.5 text-white/45 hover:text-white" aria-label={show ? "Hide password" : "Show password"}>
                  {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
              {signup && <p className="mt-1 text-xs text-white/35">{ROBOT} closes its eyes while you type your password. Promise.</p>}
            </div>
            {signup && (
              <>
                <div>
                  <label htmlFor="referral" className="mb-1.5 block text-sm text-white/70">
                    Referral code <span className="text-white/35">(optional)</span>
                  </label>
                  <input
                    id="referral"
                    value={referral}
                    onChange={(e) => setReferral(e.target.value)}
                    maxLength={16}
                    className="w-full rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-2.5 font-mono text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
                  />
                </div>
                <label className="flex items-start gap-2.5 text-sm text-white/60">
                  <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 size-4 accent-accent" />
                  <span>
                    I agree to the{" "}
                    <Link href="/legal/terms" className="text-accent underline" target="_blank">
                      Terms
                    </Link>
                    ,{" "}
                    <Link href="/legal/acceptable-use" className="text-accent underline" target="_blank">
                      Acceptable Use Policy
                    </Link>
                    ,{" "}
                    <Link href="/legal/privacy" className="text-accent underline" target="_blank">
                      Privacy Policy
                    </Link>{" "}
                    and{" "}
                    <Link href="/legal/refunds" className="text-accent underline" target="_blank">
                      Refund Policy
                    </Link>
                    .
                  </span>
                </label>
                <p className="rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs leading-relaxed text-white/50">
                  AI answers can be wrong, so check anything important. Don&apos;t enter passwords or other people&apos;s private data in chats.
                </p>
                <Turnstile ref={captcha} onToken={setCaptchaToken} onError={() => setError("The anti-bot check couldn't load. Refresh the page and try again.")} />
              </>
            )}

            <AnimatePresence>
              {error && (
                <motion.p initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="rounded-xl border border-rose/30 bg-rose/10 px-3 py-2 text-sm text-rose" role="alert">
                  {error}
                </motion.p>
              )}
            </AnimatePresence>

            <button
              type="submit"
              disabled={busy}
              className="bg-brand flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 font-medium text-ink-950 shadow-lg transition hover:brightness-110 disabled:opacity-60"
            >
              {busy && <Loader2 className="size-4 animate-spin" />}
              {signup ? "Create free account" : "Sign in"}
            </button>
          </form>

          <p className="mt-6 text-center text-sm text-white/50">
            {signup ? "Already have an account?" : "New here?"}{" "}
            <Link href={signup ? "/login" : "/signup"} className="text-accent hover:underline">
              {signup ? "Sign in" : "Create a free account"}
            </Link>
          </p>
        </div>
        <p className="mt-4 text-center text-xs text-white/30">Your chats as a guest move to your account when you sign up.</p>
      </div>
    </div>
  );
}
