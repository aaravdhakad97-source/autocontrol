import type { Metadata } from "next";
import { Faq } from "@/components/landing/Faq";
import { PricingSection } from "@/components/landing/PricingSection";
import { SiteShell } from "@/components/SiteShell";
import { CreditCosts } from "./CreditCosts";

export const metadata: Metadata = { title: "Pricing" };

export default function PricingPage() {
  return (
    <SiteShell wide>
      <div className="mx-auto max-w-3xl px-5 text-center">
        <p className="font-mono text-xs uppercase tracking-[0.22em] text-accent">Pricing</p>
        <h1 className="mt-3 font-display text-4xl font-semibold tracking-tight text-white sm:text-5xl">Pay for what gets done</h1>
        <p className="mt-4 text-white/60">
          A short answer takes 1 credit, a whole website from 20. One balance covers everything, and if something fails you get the credits
          back.
        </p>
      </div>
      <PricingSection heading={false} />
      <CreditCosts />
      <Faq />
    </SiteShell>
  );
}
