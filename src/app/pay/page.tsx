import type { Metadata } from "next";
import { SiteShell } from "@/components/SiteShell";
import { PayWithUpi } from "./PayWithUpi";

export const metadata: Metadata = { title: "Pay with UPI" };

type Search = Record<string, string | string[] | undefined>;

export default async function PayPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const one = (key: string) => (typeof search[key] === "string" ? (search[key] as string) : undefined);
  return (
    <SiteShell>
      <PayWithUpi
        first={one("pack") ?? one("plan")}
        yearlyFirst={one("interval") === "year"}
        cancelled={one("checkout") === "cancelled"}
      />
    </SiteShell>
  );
}
