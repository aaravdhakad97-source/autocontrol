"use client";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { safeNext } from "@/lib/safeNext";
import { sessionStore } from "@/lib/session";
import type { User } from "@/lib/types";
import { Logo } from "@/components/brand/Logo";

/** Opened from the emailed link: signs in once, then continues where the person was going. */
export function LinkSignIn() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // the link works once: never send it twice (React dev renders effects twice)
    started.current = true;
    const token = params.get("token") ?? "";
    api<{ user: User; next: string }>("/auth/email-link/verify", { json: { token } })
      .then((res) => {
        sessionStore.set({ user: res.user, loaded: true });
        router.replace(safeNext(res.next));
      })
      .catch((err) => setError(err instanceof Error ? err.message : "This sign-in link didn't work."));
  }, [params, router]);

  return (
    <div className="flex min-h-dvh flex-col items-center justify-center px-4">
      <Logo />
      <div className="mt-8 w-full max-w-sm rounded-xl border border-white/10 bg-ink-900 p-6 text-center">
        {error ? (
          <>
            <p className="text-white/85">{error}</p>
            <Link href="/login" className="bg-brand mt-5 inline-block rounded-lg px-4 py-2 text-sm font-medium text-ink-950">
              Back to sign in
            </Link>
          </>
        ) : (
          <p className="flex items-center justify-center gap-2 text-white/75">
            <Loader2 className="size-4 animate-spin" /> Signing you in…
          </p>
        )}
      </div>
    </div>
  );
}
