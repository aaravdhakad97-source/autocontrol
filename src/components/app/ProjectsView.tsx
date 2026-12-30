"use client";
import { FolderClosed, Plus, Star, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { Project } from "@/lib/types";
import { AppShell, PageHeader } from "./AppShell";

export function ProjectsView() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<{ projects: Project[] }>("/projects")
      .then((res) => setProjects(res.projects))
      .catch(() => setProjects([]));
  }, []);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const res = await api<{ project: Project }>("/projects", { method: "POST", json: { name: name.trim(), description: description.trim() } });
      router.push(`/projects/${res.project.id}`);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't create the project.", "error");
      setSaving(false);
    }
  }

  return (
    <AppShell title="Projects">
      <div className="mx-auto max-w-5xl px-5 py-10">
        <PageHeader
          title="Projects"
          sub="Keep related chats together, with instructions and documents every chat in the project can use."
          action={
            <button onClick={() => setCreating(true)} className="bg-brand inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950">
              <Plus className="size-4" /> New project
            </button>
          }
        />

        {projects === null ? (
          <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton h-32 rounded-xl" />
            ))}
          </div>
        ) : projects.length === 0 ? (
          <div className="mt-10 rounded-xl border border-dashed border-white/15 px-6 py-14 text-center">
            <FolderClosed className="mx-auto size-8 text-white/30" />
            <p className="mt-3 text-white/80">No projects yet</p>
            <p className="mt-1 text-sm text-white/50">Start one for a course, a client, a codebase or a book.</p>
            <button onClick={() => setCreating(true)} className="mt-5 rounded-lg border border-white/15 px-3.5 py-2 text-sm text-white/85 hover:border-white/30">
              Create a project
            </button>
          </div>
        ) : (
          <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((p) => (
              <Link key={p.id} href={`/projects/${p.id}`} className="group rounded-xl border border-white/[0.08] bg-ink-900 p-5 hover:border-white/20">
                <div className="flex items-start gap-2">
                  <h2 className="min-w-0 flex-1 truncate font-medium text-white">{p.name}</h2>
                  {p.starred && <Star className="size-4 shrink-0 text-accent" aria-label="Starred" />}
                </div>
                <p className="mt-1.5 line-clamp-2 min-h-[2.5rem] text-sm text-white/55">{p.description || "No description"}</p>
                <p className="mt-4 text-xs text-white/40">
                  {p.chats} chat{p.chats === 1 ? "" : "s"} · {p.docs} file{p.docs === 1 ? "" : "s"} · updated {p.updated_at ? timeAgo(p.updated_at) : "—"}
                </p>
              </Link>
            ))}
          </div>
        )}
      </div>

      {creating && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4" onClick={() => !saving && setCreating(false)}>
          <form
            onSubmit={create}
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-labelledby="new-project-title"
            className="glass-strong w-full max-w-lg rounded-2xl p-6"
          >
            <div className="flex items-center justify-between">
              <h2 id="new-project-title" className="font-display text-2xl text-white">
                Create a project
              </h2>
              <button type="button" onClick={() => setCreating(false)} className="rounded-md p-1 text-white/50 hover:bg-white/10" aria-label="Close">
                <X className="size-4" />
              </button>
            </div>
            <label className="mt-5 block text-sm text-white/75" htmlFor="project-name">
              What are you working on?
            </label>
            <input
              id="project-name"
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={120}
              placeholder="Name your project"
              className="mt-1.5 w-full rounded-lg border border-white/10 bg-ink-850 px-3 py-2.5 text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
            />
            <label className="mt-4 block text-sm text-white/75" htmlFor="project-description">
              What are you trying to achieve? <span className="text-white/40">(optional)</span>
            </label>
            <textarea
              id="project-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={500}
              rows={3}
              placeholder="Describe your project, goals, subject…"
              className="mt-1.5 w-full resize-none rounded-lg border border-white/10 bg-ink-850 px-3 py-2.5 text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
            />
            <div className="mt-5 flex justify-end gap-2">
              <button type="button" onClick={() => setCreating(false)} className="rounded-lg px-3.5 py-2 text-sm text-white/70 hover:bg-white/[0.06]">
                Cancel
              </button>
              <button disabled={!name.trim() || saving} className="bg-brand rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950 disabled:opacity-40">
                {saving ? "Creating…" : "Create project"}
              </button>
            </div>
          </form>
        </div>
      )}
    </AppShell>
  );
}
