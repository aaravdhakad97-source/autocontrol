import type { Metadata } from "next";
import { ChatsView } from "@/components/app/ChatsView";

export const metadata: Metadata = { title: "Chats", robots: { index: false } };

export default function ChatsPage() {
  return <ChatsView />;
}
