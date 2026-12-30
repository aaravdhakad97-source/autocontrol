import { redirect } from "next/navigation";
import { AgentSection } from "@/components/landing/AgentSection";
import { Capabilities } from "@/components/landing/Capabilities";
import { ComputerSection } from "@/components/landing/ComputerSection";
import { Faq } from "@/components/landing/Faq";
import { FinalCta } from "@/components/landing/FinalCta";
import { Footer } from "@/components/landing/Footer";
import { Hero, TryItHere } from "@/components/landing/Hero";
import { HowItWorks } from "@/components/landing/HowItWorks";
import { Navbar } from "@/components/landing/Navbar";
import { PricingSection } from "@/components/landing/PricingSection";
import { ProofSection } from "@/components/landing/ProofSection";
import { RouterGraph } from "@/components/landing/RouterGraph";
import { TrustStrip } from "@/components/landing/TrustStrip";
import { isMemberSession } from "@/lib/server/engine";

/** Signed in? The link opens your chat. Everyone else (and `/?home`) gets the front page. */
export default async function LandingPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  if ((await searchParams).home === undefined && (await isMemberSession())) redirect("/chat");
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[200] focus:rounded-lg focus:bg-white focus:px-3 focus:py-2 focus:text-ink-950">
        Skip to content
      </a>
      <Navbar />
      <main id="main" className="relative">
        <Hero />
        <ComputerSection />
        <Capabilities />
        <TryItHere />
        <HowItWorks />
        <AgentSection />
        <PricingSection />
        <RouterGraph />
        <TrustStrip />
        <ProofSection />
        <Faq />
        <FinalCta />
      </main>
      <Footer />
    </>
  );
}
