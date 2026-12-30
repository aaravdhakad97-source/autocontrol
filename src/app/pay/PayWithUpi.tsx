"use client";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { payHref, planPrice, startCheckout, usePlans } from "@/lib/billing";
import { cn, formatCredits, formatPrice } from "@/lib/format";
import { FALLBACK_PLANS } from "@/lib/plans";
import { refreshSession, useSession } from "@/lib/session";
import { toast } from "@/lib/toast";

interface Choice {
  id: string;
  kind: "plan" | "pack";
  name: string;
  detail: string;
  amount: number;
}

export function PayWithUpi({ first, yearlyFirst, cancelled }: { first?: string; yearlyFirst: boolean; cancelled: boolean }) {
  const data = usePlans();
  const { user } = useSession();
  const router = useRouter();
  const [picked, setPicked] = useState(first ?? "mini");
  const [yearly, setYearly] = useState(yearlyFirst);
  const [busy, setBusy] = useState<"upi" | "card" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const member = user && !user.is_guest;
  const loading = data === FALLBACK_PLANS;
  const canPay = data.stripe_enabled || data.test_mode;

  const plans: Choice[] = data.plans
    .filter((p) => p.price_month > 0)
    .map((p) => ({
      id: p.id,
      kind: "plan",
      name: p.per_seat ? `${p.name} (1 seat)` : p.name,
      detail: `${formatCredits(p.monthly_credits)} credits a month${p.daily_credits ? ` + ${p.daily_credits} every day` : ""}`,
      amount: planPrice(p, "inr", yearly ? "year" : "month"),
    }));
  const packs: Choice[] = data.topups.map((t) => ({ id: t.id, kind: "pack", name: t.label, detail: "One payment, never expires", amount: t.price_inr }));
  const choice = [...plans, ...packs].find((c) => c.id === picked) ?? plans[0];
  if (!choice) return null;

  const price = formatPrice(choice.amount, "inr");
  const isPlan = choice.kind === "plan";
  const current = Boolean(member && isPlan && user.plan_id === choice.id);
  // India's rule: a bigger automatic payment needs approval every time, so it can't renew by UPI.
  const tooBig = isPlan && choice.amount > data.upi_autopay_max;
  const body = isPlan ? { plan_id: choice.id, interval: yearly ? ("year" as const) : ("month" as const) } : { topup_id: choice.id };

  async function pay(method: "upi" | "card") {
    if (!member) {
      router.push(`/signup?next=${encodeURIComponent(payHref(body))}`);
      return;
    }
    setError(null);
    setBusy(method);
    try {
      const res = await startCheckout({ ...body, currency: "inr", ...(method === "upi" ? { method } : {}) });
      if (res.test_mode) {
        toast("Practice mode: added without a payment.", "success");
        await refreshSession();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't open the payment page. Please try again.");
      setBusy(null);
    }
  }

  const list = (title: string, choices: Choice[]) => (
    <fieldset className="mt-7">
      <legend className="text-sm font-medium text-white/80">{title}</legend>
      <div className="mt-2 divide-y divide-white/[0.08] overflow-hidden rounded-xl border border-white/10">
        {choices.map((c) => (
          <label
            key={c.id}
            className={cn("flex cursor-pointer items-center gap-3 px-4 py-3 transition hover:bg-white/[0.04]", c.id === choice.id && "bg-white/[0.07]")}
          >
            <input type="radio" name="what" value={c.id} checked={c.id === choice.id} onChange={() => setPicked(c.id)} className="size-4 accent-current" />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium text-white">{c.name}</span>
              <span className="block text-xs text-white/55">{c.detail}</span>
            </span>
            <span className="text-right text-sm text-white">
              {formatPrice(c.amount, "inr")}
              {c.kind === "plan" && <span className="block text-xs text-white/50">{yearly ? "a year" : "a month"}</span>}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );

  return (
    <div className="mx-auto max-w-xl">
      <h1 className="font-display text-3xl font-semibold text-white">Pay with UPI</h1>
      <p className="mt-2 text-white/60">Use Google Pay, PhonePe, Paytm, BHIM or any other UPI app. You don&apos;t need a card.</p>

      {data.stripe_test && (
        <p className="mt-5 rounded-lg border border-amber/30 bg-amber/[0.07] px-4 py-3 text-sm text-white/80">
          Test mode: no real money is taken. Stripe shows a practice QR code, so you don&apos;t need your UPI app.
        </p>
      )}
      {data.test_mode && (
        <p className="mt-5 rounded-lg border border-amber/30 bg-amber/[0.07] px-4 py-3 text-sm text-white/80">
          Practice mode: payments aren&apos;t connected, so this is added at once and nothing is charged.
        </p>
      )}
      {cancelled && <p className="mt-5 text-sm text-white/70">The payment was cancelled. Nothing was charged.</p>}

      <div className="mt-6 flex w-fit rounded-lg border border-white/15 p-0.5 text-sm" role="group" aria-label="Pay for the plan">
        {[false, true].map((y) => (
          <button
            key={String(y)}
            type="button"
            aria-pressed={yearly === y}
            onClick={() => setYearly(y)}
            className={cn("rounded-md px-3.5 py-1.5 transition", yearly === y ? "bg-white/15 text-white" : "text-white/55 hover:text-white")}
          >
            {y ? "Yearly, save 20%" : "Monthly"}
          </button>
        ))}
      </div>

      {list("Plans", plans)}
      {list("One-time credit packs", packs)}

      <div className="mt-8">
        {loading ? (
          <p className="text-sm text-white/60">Checking the ways to pay…</p>
        ) : !canPay ? (
          <p className="text-sm text-white/60">Payments aren&apos;t set up yet. Please check back soon.</p>
        ) : (
          <>
            <button
              type="button"
              onClick={() => void pay("upi")}
              disabled={busy !== null || current || tooBig || !data.upi}
              className="bg-brand flex w-full items-center justify-center gap-2 rounded-lg px-5 py-3 font-medium text-ink-950 transition hover:brightness-110 disabled:opacity-50"
            >
              {busy === "upi" && <Loader2 className="size-4 animate-spin" />}
              {current ? "This is your current plan" : `Pay ${price} with UPI`}
            </button>
            {!current && data.stripe_enabled && (
              <button
                type="button"
                onClick={() => void pay("card")}
                disabled={busy !== null}
                className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg border border-white/15 px-5 py-2.5 text-sm text-white/85 transition hover:text-white disabled:opacity-50"
              >
                {busy === "card" && <Loader2 className="size-4 animate-spin" />}
                Pay by card instead
              </button>
            )}
          </>
        )}
        {error && (
          <p role="alert" className="mt-3 text-sm text-rose">
            {error}
          </p>
        )}
        {canPay && !data.upi && <p className="mt-3 text-sm text-white/60">UPI isn&apos;t switched on yet. You can pay by card for now.</p>}
        {tooBig && (
          <p className="mt-3 text-sm text-white/60">
            UPI can&apos;t renew payments over {formatPrice(data.upi_autopay_max, "inr")} by itself. Choose Monthly, or pay by card.
          </p>
        )}
        <p className="mt-4 text-sm text-white/55">
          {data.stripe_enabled && "Stripe opens a page with a QR code. Scan it with your UPI app and approve. "}
          {isPlan
            ? `The plan renews by itself for ${price} every ${yearly ? "year" : "month"} until you cancel it in Settings.`
            : "You pay once. Nothing renews."}{" "}
          <Link href="/legal/refunds" className="underline hover:text-white">
            Refund policy
          </Link>
        </p>
      </div>
    </div>
  );
}
