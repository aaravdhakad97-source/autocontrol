import type { Metadata } from "next";
import { ScheduledView } from "@/components/app/ScheduledView";

export const metadata: Metadata = { title: "Scheduled", robots: { index: false } };

export default function ScheduledPage() {
  return <ScheduledView />;
}
