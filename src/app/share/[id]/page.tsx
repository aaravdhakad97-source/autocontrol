import type { Metadata } from "next";
import { SharedConversation } from "./SharedConversation";

export const metadata: Metadata = { title: "Shared conversation", robots: { index: false } };

export default async function SharePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <SharedConversation shareId={/^[A-Za-z0-9_-]{1,64}$/.test(id) ? id : ""} />;
}
