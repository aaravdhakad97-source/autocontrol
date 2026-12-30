import Link from "next/link";
import { Aurora } from "@/components/fx/Aurora";
import { Robot } from "@/components/robot/Robot";

export default function NotFound() {
  return (
    <main className="relative flex min-h-dvh flex-col items-center justify-center overflow-hidden px-5 text-center">
      <Aurora />
      <div className="relative">
        <Robot state="think" size={110} />
        <p className="mt-4 font-mono text-sm text-accent">404</p>
        <h1 className="mt-2 font-display text-3xl font-semibold text-white">This page wandered off.</h1>
        <p className="mt-2 text-white/55">The router looked everywhere, but nothing lives at this address.</p>
        <div className="mt-6 flex justify-center gap-3">
          <Link href="/" className="bg-brand rounded-lg px-5 py-2.5 text-sm font-medium text-ink-950">
            Go home
          </Link>
          <Link href="/chat" className="rounded-lg border border-white/15 px-5 py-2.5 text-sm text-white/85">
            Open the app
          </Link>
        </div>
      </div>
    </main>
  );
}
