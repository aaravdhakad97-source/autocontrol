import type { Metadata } from "next";
import { SiteShell } from "@/components/SiteShell";
import { StatusBoard } from "./StatusBoard";

export const metadata: Metadata = { title: "System status" };

export default function StatusPage() {
  return (
    <SiteShell>
      <StatusBoard />
    </SiteShell>
  );
}
