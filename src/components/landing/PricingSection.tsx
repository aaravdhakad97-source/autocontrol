"use client";
import { motion, useInView } from "framer-motion";
import { Check, Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { packPrice, payHref, planPrice, setCurrency, startCheckout, useCurrency, usePlans } from "@/lib/billing";
import { cn, formatCredits, formatPrice } from "@/lib/format";
import { useSession } from "@/lib/session";
import { toast } from "@/lib/toast";
import type { Plan } from "@/lib/types";
import { SectionHeading } from "../fx/Reveal";

function monthlyEquivalent(plan: Plan): number {
  return plan.monthly_credits + plan.signup_credits + plan.daily_credits * 30;
}

function CreditMeter({ plan, max, costs }: { plan: Plan; max: number; costs: Record<string, number> }) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once: true });
  const credits = monthlyEquivalent(plan);
  const ratio = Math.max(0.04, Math.min(1, credits / max));
  const chats = Math.floor(credits / (costs.chat || 1));
  const sites = Math.floor(credits / (costs.website_build || 20));
  const images = Math.floor(credits / (costs.image || 5));
  return (
    <div ref={ref} className="mt-5">
      <div className="mb-1.5 flex items-baseline justify-between text-xs">
        <span className="text-white/50">{!plan.monthly_credits ? "First month (signup + daily)" : plan.daily_credits ? "Credits / month (with daily)" : "Credits / month"}</span>
        <span className="font-mono text-white">{formatCredits(credits)}</span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-white/[0.07]">
        <motion.div className="bg-brand h-full rounded-full text-ink-950" initial={{ width: 0 }} animate={{ width: inView ? `${ratio * 100}%` : 0 }} transition={{ duration: 1.2, ease: [0.22, 1, 0.36, 1] }} />
      </div>
      <p className="mt-1.5 text-[11px] text-white/40">
        Up to {formatCredits(chats)} answers, or {formatCredits(sites)} websites, or {formatCredits(images)} pictures
      </p>
    </div>
  );
}

export function PricingSection({ heading = true }: { heading?: boolean }) {
  const data = usePlans();
  const currency = useCurrency();
  const upi = currency === "inr" && data.upi; // the UPI page offers cards too
  const { user } = useSession();
  const router = useRouter();
  const [yearly, setYearly] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const max = Math.max(...data.plans.map(monthlyEquivalent), 1);
  const member = user && !user.is_guest;

  async function choose(plan: Plan) {
    if (plan.id === "free") {
      router.push(member ? "/chat" : "/signup");
      return;
    }
    if (upi) {
      router.push(payHref({ plan_id: plan.id, interval: yearly ? "year" : "month" }));
      return;
    }
    if (!member) {
      router.push(`/signup?plan=${plan.id}&interval=${yearly ? "year" : "month"}`);
      return;
    }
    setBusy(plan.id);
    try {
      const res = await startCheckout({ plan_id: plan.id, interval: yearly ? "year" : "month" });
      if (res.test_mode) toast(`${plan.name} activated in test mode — no payment was taken.`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't start checkout.", "error");
    } finally {
      setBusy(null);
    }
  }

  async function topup(id: string) {
    if (upi) {
      router.push(payHref({ topup_id: id }));
      return;
    }
    if (!member) {
      router.push("/signup");
      return;
    }
    setBusy(id);
    try {
      const res = await startCheckout({ topup_id: id });
      if (res.test_mode) toast("Credits added in test mode — no payment was taken.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't start checkout.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section id="pricing" className={cn("relative scroll-mt-24", heading ? "py-20 sm:py-28" : "pb-20 pt-10 sm:pb-28")}>
      <div className="mx-auto max-w-6xl px-5">
        {heading && (
          <SectionHeading
            eyebrow="Pricing"
            title="Start free. Upgrade when it clicks."
            sub="Pay for what gets done. A short answer takes 1 credit, a whole website from 20. If something fails, you get the credits back."
          />
        )}

        <div className="mt-10 flex flex-wrap items-center justify-center gap-x-8 gap-y-4 text-sm">
          <div role="group" aria-label="Currency" className="flex rounded-lg border border-white/15 p-0.5">
            {(["inr", "usd"] as const).map((c) => (
              <button
                key={c}
                aria-pressed={currency === c}
                onClick={() => setCurrency(c)}
                className={cn("rounded-md px-3.5 py-1.5 transition", currency === c ? "bg-white/15 text-white" : "text-white/50 hover:text-white")}
              >
                {c === "inr" ? "₹ Rupees" : "$ Dollars"}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-3">
          <span className={cn(!yearly ? "text-white" : "text-white/45")}>Monthly</span>
          <button
            role="switch"
            aria-checked={yearly}
            aria-label="Bill yearly"
            onClick={() => setYearly((v) => !v)}
            className={cn("relative h-7 w-12 rounded-full border border-white/15 transition", yearly ? "bg-accent/60" : "bg-white/10")}
          >
            <motion.span layout className="absolute top-0.5 size-[22px] rounded-full bg-white shadow" style={{ left: yearly ? 24 : 3 }} transition={{ type: "spring", stiffness: 500, damping: 32 }} />
          </button>
          <span className={cn(yearly ? "text-white" : "text-white/45")}>
            Yearly <span className="rounded-md bg-mint/15 px-2 py-0.5 text-xs text-mint">save 20%</span>
          </span>
          </div>
        </div>
        {upi && (
          <p className="mt-4 text-center text-sm text-white/60">
            No card? <Link href="/pay" className="text-white underline underline-offset-2">Pay with UPI</Link>
          </p>
        )}
        {data.stripe_test && (
          <p className="mt-3 text-center text-xs text-amber/80">Test mode: Stripe&apos;s practice pages open and no real money is taken.</p>
        )}
        {data.test_mode && (
          <p className="mt-3 text-center text-xs text-amber/80">Test mode: Stripe isn&apos;t connected yet, so upgrades activate instantly and nothing is charged.</p>
        )}

        <div className="mt-10 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {data.plans.map((plan) => {
            const yearPrice = planPrice(plan, currency, "year");
            // Whole rupees read better; the exact yearly amount is on the line below.
            const price = !yearly ? planPrice(plan, currency) : currency === "inr" ? Math.round(yearPrice / 1200) * 100 : Math.round(yearPrice / 12);
            const current = user?.plan_id === plan.id && member;
            return (
              <div
                key={plan.id}
                className={cn(
                  "relative flex flex-col rounded-xl p-6",
                  plan.popular ? "border border-white/25 bg-ink-850" : "border border-white/[0.08] bg-white/[0.02]",
                )}
              >
                {plan.popular && (
                  <span className="absolute -top-3 left-1/2 -translate-x-1/2 rounded-md bg-white px-3 py-1 text-xs font-medium text-ink-950">
                    Recommended
                  </span>
                )}
                <h3 className="font-display text-xl font-semibold text-white">{plan.name}</h3>
                <p className="mt-1 min-h-[40px] text-sm text-white/50">{plan.blurb}</p>
                <div className="mt-5 flex items-baseline gap-1">
                  <span className="font-display text-4xl font-semibold text-white">{formatPrice(price, currency)}</span>
                  <span className="text-sm text-white/45">/ month{plan.per_seat ? " per seat" : ""}</span>
                </div>
                <p className="h-5 text-xs text-white/40">{yearly && yearPrice > 0 ? `${formatPrice(yearPrice, currency)} billed yearly` : ""}</p>
                <CreditMeter plan={plan} max={max} costs={data.credit_costs} />
                <ul className="mt-6 flex-1 space-y-2.5">
                  {plan.features.map((f) => (
                    <li key={f} className="flex items-start gap-2 text-sm text-white/75">
                      <Check className="mt-0.5 size-4 shrink-0 text-mint" /> {f}
                    </li>
                  ))}
                </ul>
                <button
                  onClick={() => void choose(plan)}
                  disabled={busy !== null || Boolean(current)}
                  className={cn(
                    "mt-7 inline-flex items-center justify-center gap-2 rounded-lg px-5 py-2.5 text-sm font-medium transition disabled:opacity-60",
                    plan.popular ? "bg-brand text-ink-950 shadow-lg hover:brightness-110" : "border border-white/15 text-white hover:bg-white/5",
                  )}
                >
                  {busy === plan.id && <Loader2 className="size-4 animate-spin" />}
                  {current ? "Current plan" : plan.id === "free" ? (member ? "Open the app" : "Start free") : `Get ${plan.name}`}
                </button>
              </div>
            );
          })}
        </div>

        {data.topups.length > 0 && (
          <div className="mx-auto mt-10 max-w-3xl rounded-xl border border-white/[0.08] bg-white/[0.02] p-5">
            <p className="text-center text-sm text-white/60">Need a boost? One-time credit packs never expire.</p>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              {data.topups.map((t) => (
                <button
                  key={t.id}
                  onClick={() => void topup(t.id)}
                  disabled={busy !== null}
                  className="flex items-center justify-between rounded-xl border border-white/10 px-4 py-3 text-left transition hover:border-accent/40 disabled:opacity-60"
                >
                  <span className="text-sm text-white">{t.label}</span>
                  <span className="font-mono text-sm text-accent">{busy === t.id ? <Loader2 className="size-4 animate-spin" /> : formatPrice(packPrice(t, currency), currency)}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
