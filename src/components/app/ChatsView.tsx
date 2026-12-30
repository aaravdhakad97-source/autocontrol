"use client";
import { FolderClosed, Plus, Search, Star } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import type { Conversation } from "@/lib/types";
import { AppShell, PageHeader } from "./AppShell";

export function ChatsView() {
  const [q, setQ] = useState("");
  const [list, setList] = useState<Conversation[] | null>(null);

  useEffect(() => {
    const id = window.setTimeout(() => {
      api<{ conversations: Conversation[] }>(`/conversations?limit=200${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`)
        .then((res) => setList(res.conversations))
        .catch(() => setList([]));
    }, q ? 250 : 0);
    return () => window.clearTimeout(id);
  }, [q]);

  return (
    <AppShell title="Chats">
      <div className="mx-auto max-w-3xl px-5 py-10">
        <PageHeader
          title="Your chats"
          action={
            <Link href="/chat" className="bg-brand inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950">
              <Plus className="size-4" /> New chat
            </Link>
          }
        />
        <label className="mt-6 flex items-center gap-2.5 rounded-xl border border-white/10 bg-ink-850 px-3.5 py-2.5 focus-within:border-accent/50">
          <Search className="size-4 text-white/40" />
          <span className="sr-only">Search your chats</span>
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search your chats…"
            className="min-w-0 flex-1 bg-transparent text-white placeholder:text-white/35 focus:outline-none"
          />
        </label>
        <p className="mt-4 text-sm text-white/45">
          {list === null ? "Loading…" : q ? `${list.length} chat${list.length === 1 ? "" : "s"} match “${q}”` : `${list.length} chat${list.length === 1 ? "" : "s"}`}
        </p>
        <ul className="mt-2 divide-y divide-white/[0.07] border-y border-white/[0.07]">
          {(list ?? []).map((c) => (
            <li key={c.id}>
              <Link href={`/chat/${c.id}`} className="flex items-center gap-3 px-1 py-3 hover:bg-white/[0.03]">
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-white">{c.title}</span>
                  <span className="text-xs text-white/45">Last message {c.updated_at ? timeAgo(c.updated_at) : "—"}</span>
                </span>
                {c.project_id && <FolderClosed className="size-4 shrink-0 text-white/35" aria-label="In a project" />}
                {c.pinned && <Star className="size-4 shrink-0 text-accent" aria-label="Starred" />}
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </AppShell>
  );
}
