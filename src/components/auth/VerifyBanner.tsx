"use client";
/** Shown above the composer until the account confirms its email (free credits wait for it). */
import { Loader2, MailCheck } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { refreshSession } from "@/lib/session";
import { toast } from "@/lib/toast";
import type { User } from "@/lib/types";
import { devLinkPath, readDevLink, rememberDevLink, type VerificationResult } from "./verify";

export function VerifyBanner({ user }: { user: User }) {
  const [sending, setSending] = useState(false);
  const [devLink, setDevLink] = useState<string | null>(null);

  useEffect(() => setDevLink(readDevLink()), []);

  // Confirming in another tab: pick it up when the user comes back to this one.
  useEffect(() => {
    const onFocus = () => void refreshSession();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  async function resend() {
    setSending(true);
    try {
      const res = await api<VerificationResult>("/auth/resend-verification", { method: "POST" });
      if (res.already_verified) {
        await refreshSession();
        return;
      }
      rememberDevLink(res.dev_url);
      setDevLink(res.dev_url);
      toast(res.sent ? `Sent a new link to ${user.email}.` : res.dev_url ? "No email service is set up, so here's the link (development only)." : "Couldn't send the email. Try again in a minute.", res.sent || res.dev_url ? "success" : "error");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't send the email.", "error");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-xl border border-accent/25 bg-accent/[0.07] px-3 py-2 text-xs text-accent" role="status">
      <MailCheck className="size-4 shrink-0" />
      <span className="min-w-0 flex-1 text-white/75">
        Confirm your email to unlock your free credits. We sent a link to <strong className="text-white">{user.email}</strong>.
      </span>
      {devLink && (
        <Link href={devLinkPath(devLink)} className="font-medium underline underline-offset-2">
          Open link (dev)
        </Link>
      )}
      <button onClick={() => void resend()} disabled={sending} className="inline-flex items-center gap-1 font-medium underline underline-offset-2 disabled:opacity-60">
        {sending && <Loader2 className="size-3 animate-spin" />}
        Send again
      </button>
    </div>
  );
}
