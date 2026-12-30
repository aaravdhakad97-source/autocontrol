"use client";
import { useEffect, useState, useSyncExternalStore } from "react";
import { api } from "./api";
import { FALLBACK_PLANS } from "./plans";
import type { Plan, PlansResponse, Topup } from "./types";

export type Currency = "usd" | "inr";
const CURRENCY_KEY = "lumisk-currency";
const watchers = new Set<() => void>();
let chosen: Currency | null = null;

/** What the person picked, else rupees on a computer set to India's time. */
export function currentCurrency(): Currency {
  if (chosen) return chosen;
  try {
    const saved = window.localStorage.getItem(CURRENCY_KEY);
    if (saved === "usd" || saved === "inr") return (chosen = saved);
  } catch {
    /* storage is blocked */
  }
  return (chosen = /^Asia\/(Kolkata|Calcutta)$/.test(Intl.DateTimeFormat().resolvedOptions().timeZone) ? "inr" : "usd");
}

export function setCurrency(currency: Currency) {
  chosen = currency;
  try {
    window.localStorage.setItem(CURRENCY_KEY, currency);
  } catch {
    /* storage is blocked: it lasts until the page is closed */
  }
  watchers.forEach((notify) => notify());
}

export function useCurrency(): Currency {
  return useSyncExternalStore(
    (notify) => {
      watchers.add(notify);
      return () => watchers.delete(notify);
    },
    currentCurrency,
    () => "usd",
  );
}

export function planPrice(plan: Plan, currency: Currency, interval: "month" | "year" = "month"): number {
  if (currency === "inr") return interval === "year" ? plan.inr_year : plan.inr_month;
  return interval === "year" ? plan.price_year : plan.price_month;
}

export function packPrice(pack: Topup, currency: Currency): number {
  return currency === "inr" ? pack.price_inr : pack.price_cents;
}

export function usePlans(): PlansResponse {
  const [plans, setPlans] = useState<PlansResponse>(FALLBACK_PLANS);
  useEffect(() => {
    let alive = true;
    api<PlansResponse>("/billing/plans")
      .then((p) => alive && setPlans(p))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  return plans;
}

export interface CheckoutBody {
  plan_id?: string;
  topup_id?: string;
  interval?: "month" | "year";
  seats?: number;
  currency?: Currency;
  /** Only UPI. Left out, Stripe shows every way to pay that is switched on. */
  method?: "upi";
}

/** The UPI page, with this plan or pack already chosen. */
export function payHref({ plan_id, topup_id, interval }: CheckoutBody): string {
  return topup_id ? `/pay?pack=${topup_id}` : `/pay?plan=${plan_id}${interval === "year" ? "&interval=year" : ""}`;
}

/** Starts Stripe Checkout (or instant test-mode activation in local dev) and navigates there. */
export async function startCheckout(body: CheckoutBody): Promise<{ test_mode?: boolean }> {
  const res = await api<{ url: string; test_mode?: boolean }>("/billing/checkout", { json: { currency: currentCurrency(), ...body } });
  if (res.url) window.location.href = res.url;
  return res;
}

export async function openPortal(): Promise<void> {
  const res = await api<{ url: string }>("/billing/portal", { method: "POST" });
  if (res.url) window.location.href = res.url;
}
