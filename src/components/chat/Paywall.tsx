"use client";
import { AnimatePresence, motion } from "framer-motion";
import { Check, Loader2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { packPrice, payHref, planPrice, startCheckout, useCurrency, usePlans } from "@/lib/billing";
import { cn, formatCredits, formatPrice } from "@/lib/format";
import { refreshSession, useSession } from "@/lib/session";
import { toast } from "@/lib/toast";
import { madeList, useUsage } from "@/lib/usage";
import { Robot } from "../robot/Robot";

export type PaywallReason = "trial_over" | "insufficient_credits" | "upgrade_required" | "low_credits";

export interface PaywallState {
  reason: PaywallReason;
  message?: string;
  balance?: number;
  needed?: number;
}

export function Paywall({ state, onClose }: { state: PaywallState | null; onClose: () => void }) {
  const plans = usePlans();
  const currency = useCurrency();
  const router = useRouter();
  const { user } = useSession();
  const [busy, setBusy] = useState<string | null>(null);
  const usage = useUsage(state !== null && Boolean(user) && !user?.is_guest, state);

  useEffect(() => {
    if (!state) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state, onClose]);

  async function buy(body: { plan_id?: string; topup_id?: string }) {
    if (currency === "inr" && plans.upi) {
      router.push(payHref(body)); // UPI or card
      return;
    }
    const id = body.plan_id ?? body.topup_id ?? "";
    setBusy(id);
    try {
      const res = await startCheckout({ ...body, interval: "month" });
      if (res.test_mode) {
        toast("Done — activated in test mode (no payment taken).", "success");
        await refreshSession();
        onClose();
      }
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't start checkout.", "error");
    } finally {
      setBusy(null);
    }
  }

  const guest = state?.reason === "trial_over";
  const title = guest
    ? "You've used your free tries"
    : state?.reason === "upgrade_required"
      ? "That needs a paid plan"
      : state?.reason === "low_credits"
        ? "Running low on credits"
        : "You're out of credits for this";
  // Cheapest first; when a better model is the problem, only plans that include one.
  const offer = state?.reason === "upgrade_required" ? ["starter", "pro", "ultra"] : ["mini", "starter", "pro", "ultra"];
  const paid = plans.plans.filter((p) => offer.includes(p.id) && p.id !== user?.plan_id).slice(0, 3);
  // The plan that covers how this person really uses it, when their own numbers say so.
  const fits = usage?.fits ? plans.plans.find((p) => p.id === usage.fits) : undefined;
  if (fits && offer.includes(fits.id) && !paid.includes(fits)) paid.splice(-1, 1, fits);
  const made = usage ? madeList(usage).slice(0, 3) : [];

  return (
    <AnimatePresence>
      {state && (
        <motion.div className="fixed inset-0 z-[70] grid place-items-center bg-black/60 p-4 backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose}>
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={title}
            className="glass-strong relative w-full max-w-lg rounded-xl p-6 shadow-2xl"
            initial={{ scale: 0.95, y: 12 }}
            animate={{ scale: 1, y: 0 }}
            exit={{ scale: 0.95, y: 12 }}
            onClick={(e) => e.stopPropagation()}
          >
            <button onClick={onClose} className="absolute top-4 right-4 rounded-full p-1.5 text-white/50 hover:bg-white/10 hover:text-white" aria-label="Close">
              <X className="size-4" />
            </button>
            <div className="flex items-center gap-4">
              <Robot state={state.reason === "low_credits" ? "lowbattery" : "empty"} size={70} look={false} battery={state.reason === "low_credits" ? 0.15 : 0} />
              <div>
                <h2 className="font-display text-xl font-semibold text-white">{title}</h2>
                <p className="mt-1 text-sm text-white/60">
                  {guest
                    ? "Create a free account to get 50 credits right away, plus 10 more every day. No card needed."
                    : (state.message ??
                      (state.needed !== undefined
                        ? `This needs about ${state.needed} credits and you have ${state.balance ?? 0}.`
                        : "Top up or upgrade to keep going."))}
                </p>
              </div>
            </div>

            {guest ? (
              <div className="mt-6 flex flex-col gap-2 sm:flex-row">
                <Link href="/signup" className="bg-brand flex-1 rounded-lg px-5 py-2.5 text-center font-medium text-ink-950">
                  Create free account
                </Link>
                <Link href="/login" className="flex-1 rounded-lg border border-white/15 px-5 py-2.5 text-center text-white/85">
                  I have an account
                </Link>
              </div>
            ) : (
              <>
                {made.length > 0 && (
                  <p className="mt-5 text-sm text-white/70">
                    In the last 30 days it made you {new Intl.ListFormat("en").format(made.map((m) => `${m.count} ${m.label}`))}.
                  </p>
                )}
                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  {paid.map((p) => (
                    <button
                      key={p.id}
                      onClick={() => void buy({ plan_id: p.id })}
                      disabled={busy !== null}
                      className={cn(
                        "rounded-xl border p-4 text-left transition hover:border-accent/50 disabled:opacity-60",
                        p.id === fits?.id ? "border-accent/60" : "border-white/10",
                      )}
                    >
                      <div className="flex items-baseline justify-between sm:block">
                        <span className="block font-display font-semibold text-white">{p.name}</span>
                        <span className="text-sm text-white/70">{formatPrice(planPrice(p, currency), currency)}/mo</span>
                      </div>
                      <p className="mt-1 text-xs text-white/50">{formatCredits(p.monthly_credits)} credits every month</p>
                      {p.id === fits?.id && <p className="mt-2 text-xs text-accent">Fits how much you use it</p>}
                      <p className="mt-2 flex items-center gap-1 text-xs text-mint">
                        {busy === p.id ? <Loader2 className="size-3.5 animate-spin" /> : <Check className="size-3.5" />} {p.features[1]}
                      </p>
                    </button>
                  ))}
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  {plans.topups.map((t) => (
                    <button
                      key={t.id}
                      onClick={() => void buy({ topup_id: t.id })}
                      disabled={busy !== null}
                      className="rounded-md border border-white/10 px-3 py-1.5 text-xs text-white/75 hover:border-accent/40 disabled:opacity-60"
                    >
                      {busy === t.id ? "…" : `${t.label} · ${formatPrice(packPrice(t, currency), currency)}`}
                    </button>
                  ))}
                </div>
                {plans.test_mode && <p className="mt-3 text-xs text-amber/80">Test mode: nothing is charged; plans and credits activate instantly.</p>}
              </>
            )}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
