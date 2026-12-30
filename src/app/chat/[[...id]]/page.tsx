import type { Metadata } from "next";
import { ChatApp } from "@/components/chat/ChatApp";
import { isMemberSession } from "@/lib/server/engine";

export const metadata: Metadata = { title: "Chat", robots: { index: false } };

export default async function ChatPage({
  params,
  searchParams,
}: {
  params: Promise<{ id?: string[] }>;
  searchParams: Promise<{ mode?: string | string[]; project?: string | string[] }>;
}) {
  const [{ id }, query, member] = await Promise.all([params, searchParams, isMemberSession()]);
  const conversationId = id?.[0] && /^[A-Za-z0-9_-]{1,64}$/.test(id[0]) ? id[0] : null;
  const mode = typeof query.mode === "string" ? query.mode : null;
  const project = typeof query.project === "string" && /^[A-Za-z0-9]{1,32}$/.test(query.project) ? query.project : null;
  return <ChatApp initialId={conversationId} initialMode={mode} initialProject={project} memberHint={member} />;
}
