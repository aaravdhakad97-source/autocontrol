"use client";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { rememberDevLink } from "@/components/auth/verify";
import { Logo } from "@/components/brand/Logo";
import { Aurora } from "@/components/fx/Aurora";
import { api, ApiError } from "@/lib/api";
import { refreshSession, sessionStore } from "@/lib/session";
import type { User } from "@/lib/types";

type State = { kind: "working" } | { kind: "done"; credits: number | null; already: boolean } | { kind: "failed"; message: string; expired: boolean };

export function VerifyView() {
  const params = useSearchParams();
  const token = params.get("token") ?? "";
  const [state, setState] = useState<State>({ kind: "working" });
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // React dev mode runs effects twice; one request is enough
    started.current = true;
    if (!token) {
      setState({ kind: "failed", message: "This page needs the link from your email.", expired: false });
      return;
    }
    api<{ ok: boolean; already_verified: boolean; user: User | null }>("/auth/verify-email", { json: { token } })
      .then((res) => {
        rememberDevLink(null);
        if (res.user) sessionStore.set({ user: res.user, loaded: true });
        else void refreshSession();
        setState({ kind: "done", credits: res.user?.credits ?? null, already: res.already_verified });
      })
      .catch((err) =>
        setState({
          kind: "failed",
          message: err instanceof Error ? err.message : "Something went wrong. Please try again.",
          expired: err instanceof ApiError && err.code === "expired_token",
        }),
      );
  }, [token]);

  return (
    <div className="relative flex min-h-dvh items-center justify-center overflow-hidden px-4 py-16">
      <Aurora />
      <div className="relative w-full max-w-md">
        <div className="mb-6 flex justify-center">
          <Logo />
        </div>
        <div className="glass-strong rounded-xl p-6 text-center shadow-2xl sm:p-8" aria-live="polite">
          {state.kind === "working" && (
            <>
              <Loader2 className="mx-auto size-8 animate-spin text-accent" />
              <h1 className="font-display mt-4 text-xl font-semibold text-white">Confirming your email…</h1>
            </>
          )}
          {state.kind === "done" && (
            <>
              <CheckCircle2 className="mx-auto size-10 text-mint" />
              <h1 className="font-display mt-4 text-2xl font-semibold text-white">{state.already ? "Already confirmed" : "Email confirmed"}</h1>
              <p className="mt-2 text-sm text-white/60">
                {state.already
                  ? "This address was confirmed before. You're all set."
                  : state.credits !== null
                    ? `Your free credits are in: you have ${state.credits} credits.`
                    : "Your free credits are in. Sign in to start."}
              </p>
              <Link href="/chat" className="bg-brand mt-6 inline-flex rounded-xl px-5 py-2.5 text-sm font-medium text-ink-950 shadow-lg hover:brightness-110">
                Start chatting
              </Link>
            </>
          )}
          {state.kind === "failed" && (
            <>
              <XCircle className="mx-auto size-10 text-rose" />
              <h1 className="font-display mt-4 text-2xl font-semibold text-white">{state.expired ? "Link expired" : "Couldn't confirm"}</h1>
              <p className="mt-2 text-sm text-white/60">{state.message}</p>
              <div className="mt-6 flex justify-center gap-2">
                <Link href="/chat" className="rounded-xl border border-white/15 px-4 py-2.5 text-sm text-white/80 hover:bg-white/10">
                  Open the app
                </Link>
                <Link href="/login?next=/chat" className="bg-brand rounded-xl px-4 py-2.5 text-sm font-medium text-ink-950 hover:brightness-110">
                  Sign in
                </Link>
              </div>
              <p className="mt-4 text-xs text-white/40">Signed in, you can ask for a new link from the banner above the message box.</p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
