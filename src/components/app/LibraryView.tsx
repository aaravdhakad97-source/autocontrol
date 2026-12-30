"use client";
import { FileCode2, Globe, ImageIcon } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { cn, timeAgo } from "@/lib/format";
import type { LibraryItem } from "@/lib/types";
import { AppShell, PageHeader } from "./AppShell";

const TABS: { id: "all" | LibraryItem["kind"]; label: string }[] = [
  { id: "all", label: "All" },
  { id: "website", label: "Websites" },
  { id: "image", label: "Images" },
  { id: "files", label: "Agent files" },
];

export function LibraryView() {
  const [items, setItems] = useState<LibraryItem[] | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("all");

  useEffect(() => {
    api<{ items: LibraryItem[] }>("/library")
      .then((res) => setItems(res.items))
      .catch(() => setItems([]));
  }, []);

  const shown = (items ?? []).filter((i) => tab === "all" || i.kind === tab);
  return (
    <AppShell title="Library">
      <div className="mx-auto max-w-6xl px-5 py-10">
        <PageHeader title="Library" sub="Everything the models made for you: websites, images and the files agents created." />
        <div role="tablist" aria-label="Filter" className="mt-6 flex gap-1 border-b border-white/[0.07]">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={cn("-mb-px border-b-2 px-3 py-2 text-sm", tab === t.id ? "border-accent text-white" : "border-transparent text-white/55 hover:text-white")}
            >
              {t.label}
            </button>
          ))}
        </div>
        {items === null ? (
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton h-44 rounded-xl" />
            ))}
          </div>
        ) : shown.length === 0 ? (
          <p className="mt-10 text-center text-white/50">
            Nothing here yet. Ask for a website, an image or give an agent a task, and it shows up here.
          </p>
        ) : (
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((item, i) => (
              <Link
                key={`${item.message_id}-${i}`}
                href={`/chat/${item.conversation_id}`}
                className="group overflow-hidden rounded-xl border border-white/[0.08] bg-ink-900 hover:border-white/20"
              >
                <div className="grid h-36 place-items-center border-b border-white/[0.07] bg-white/[0.03]">
                  {item.kind === "image" && item.url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={item.url} alt={item.title} className="h-full w-full object-cover" loading="lazy" />
                  ) : item.kind === "website" ? (
                    <Globe className="size-8 text-white/30" />
                  ) : item.kind === "files" ? (
                    <FileCode2 className="size-8 text-white/30" />
                  ) : (
                    <ImageIcon className="size-8 text-white/30" />
                  )}
                </div>
                <div className="p-3.5">
                  <p className="truncate text-sm font-medium text-white">{item.title}</p>
                  <p className="mt-0.5 truncate text-xs text-white/45">
                    {item.chat} · {item.created_at ? timeAgo(item.created_at) : ""}
                  </p>
                  {item.files && <p className="mt-1.5 truncate font-mono text-[11px] text-white/40">{item.files.join("  ")}</p>}
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </AppShell>
  );
}
