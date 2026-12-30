"use client";
import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";
import { reportError } from "@/lib/report";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => reportError(error, "render", error.digest ?? ""), [error]);

  return (
    <div className="flex min-h-dvh items-center justify-center bg-ink-950 px-4">
      <div className="glass-strong w-full max-w-md rounded-xl p-8 text-center shadow-2xl">
        <h1 className="font-display text-2xl font-semibold text-white">Something went wrong</h1>
        <p className="mt-2 text-sm text-white/60">This page hit an error. It has been reported, and your chats are safe.</p>
        <div className="mt-6 flex justify-center gap-2">
          <button onClick={reset} className="bg-brand inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium text-ink-950 hover:brightness-110">
            <RotateCcw className="size-4" /> Try again
          </button>
          <Link href="/" className="rounded-xl border border-white/15 px-4 py-2.5 text-sm text-white/80 hover:bg-white/10">
            Go home
          </Link>
        </div>
      </div>
    </div>
  );
}
