import type { Metadata } from "next";
import { SiteShell } from "@/components/SiteShell";
import { SettingsView } from "./SettingsView";

export const metadata: Metadata = { title: "Settings", robots: { index: false } };

export default function SettingsPage() {
  return (
    <SiteShell>
      <SettingsView />
    </SiteShell>
  );
}
