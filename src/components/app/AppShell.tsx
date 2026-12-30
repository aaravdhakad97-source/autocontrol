"use client";
/** The app frame for pages outside the chat (Chats, Projects, Library): the same sidebar, a page column. */
import { Menu } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { refreshSession, useSession } from "@/lib/session";
import type { Conversation } from "@/lib/types";
import { Sidebar } from "../chat/Sidebar";

export function AppShell({ title, children }: { title: string; children: React.ReactNode }) {
  const router = useRouter();
  const { user, loaded } = useSession();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [listLoaded, setListLoaded] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!loaded) void refreshSession();
  }, [loaded]);
  useEffect(() => {
    api<{ conversations: Conversation[] }>("/conversations?limit=100")
      .then((res) => setConversations(res.conversations))
      .catch(() => undefined)
      .finally(() => setListLoaded(true));
  }, [user?.id]);

  return (
    <div className="flex h-dvh overflow-hidden bg-ink-950">
      <Sidebar
        user={user}
        sessionLoaded={loaded}
        historyLoaded={listLoaded}
        conversations={conversations}
        activeId={null}
        open={open}
        onClose={() => setOpen(false)}
        onNew={() => router.push("/chat")}
        onOpen={(id) => router.push(`/chat/${id}`)}
        onChanged={(c) => setConversations((list) => list.map((x) => (x.id === c.id ? c : x)))}
        onDeleted={(id) => setConversations((list) => list.filter((x) => x.id !== id))}
      />
      <main className="scrollbar-thin min-w-0 flex-1 overflow-y-auto">
        <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-white/[0.07] bg-ink-950 px-3 py-2.5 lg:hidden">
          <button onClick={() => setOpen(true)} className="rounded-lg p-2 text-white/70 hover:bg-white/10" aria-label="Open sidebar">
            <Menu className="size-5" />
          </button>
          <span className="text-sm font-medium text-white/85">{title}</span>
        </div>
        {loaded && (!user || user.is_guest) ? <SignInPrompt what={title} /> : children}
      </main>
    </div>
  );
}

function SignInPrompt({ what }: { what: string }) {
  return (
    <div className="mx-auto max-w-md px-6 py-24 text-center">
      <h1 className="font-display text-3xl text-white">{what} need an account</h1>
      <p className="mt-3 text-white/60">Sign in to keep your chats, organise them into projects and find everything you made.</p>
      <div className="mt-6 flex justify-center gap-3">
        <Link href="/signup" className="bg-brand rounded-lg px-4 py-2 text-sm font-medium text-ink-950">
          Sign up
        </Link>
        <Link href="/login" className="rounded-lg border border-white/15 px-4 py-2 text-sm text-white/85">
          Sign in
        </Link>
      </div>
    </div>
  );
}

export function PageHeader({ title, sub, action }: { title: string; sub?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="font-display text-3xl font-normal tracking-tight text-white sm:text-4xl">{title}</h1>
        {sub && <p className="mt-1.5 text-white/55">{sub}</p>}
      </div>
      {action}
    </div>
  );
}
