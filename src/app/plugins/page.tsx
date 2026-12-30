import type { Metadata } from "next";
import { PluginsView } from "@/components/app/PluginsView";

export const metadata: Metadata = { title: "Plugins", robots: { index: false } };

export default function PluginsPage() {
  return <PluginsView />;
}
