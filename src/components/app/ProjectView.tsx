"use client";
import { ArrowLeft, FileText, Loader2, Plus, Star, Trash2, Upload, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn, timeAgo } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { Conversation, Project, ProjectDoc } from "@/lib/types";
import { formatBytes, UPLOAD_ACCEPT, uploadFile } from "@/lib/uploads";
import { AppShell } from "./AppShell";

type Detail = { project: Project; docs: ProjectDoc[]; conversations: Conversation[] };

export function ProjectView({ id }: { id: string }) {
  const router = useRouter();
  const [data, setData] = useState<Detail | null>(null);
  const [missing, setMissing] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [savingInstructions, setSavingInstructions] = useState(false);
  const [pasting, setPasting] = useState(false);
  const [pasteName, setPasteName] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [uploading, setUploading] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  async function load() {
    try {
      const res = await api<Detail>(`/projects/${id}`);
      setData(res);
      setInstructions(res.project.instructions);
    } catch {
      setMissing(true);
    }
  }
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  async function patch(body: Partial<Pick<Project, "name" | "description" | "instructions" | "starred">>) {
    const res = await api<{ project: Project }>(`/projects/${id}`, { method: "PATCH", json: body });
    setData((d) => (d ? { ...d, project: { ...d.project, ...res.project } } : d));
  }

  async function saveInstructions() {
    setSavingInstructions(true);
    try {
      await patch({ instructions });
      toast("Instructions saved. Every chat in this project follows them.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't save.", "error");
    } finally {
      setSavingInstructions(false);
    }
  }

  async function addFiles(files: FileList | null) {
    if (!files?.length) return;
    setUploading(true);
    try {
      for (const file of Array.from(files)) {
        const uploaded = await uploadFile(file);
        await api(`/projects/${id}/docs`, { method: "POST", json: { file_id: uploaded.id, name: file.name } });
      }
      await load();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't add that file.", "error");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function addText(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api(`/projects/${id}/docs`, { method: "POST", json: { name: pasteName.trim() || "Pasted text", content: pasteText } });
      setPasting(false);
      setPasteName("");
      setPasteText("");
      await load();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't add that text.", "error");
    }
  }

  async function removeDoc(docId: string) {
    try {
      await api(`/projects/${id}/docs/${docId}`, { method: "DELETE" });
      setData((d) => (d ? { ...d, docs: d.docs.filter((x) => x.id !== docId) } : d));
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't remove it.", "error");
    }
  }

  async function deleteProject() {
    try {
      await api(`/projects/${id}`, { method: "DELETE" });
      router.push("/projects");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't delete the project.", "error");
    }
  }

  if (missing) {
    return (
      <AppShell title="Project">
        <div className="mx-auto max-w-md px-6 py-24 text-center">
          <p className="text-white/80">This project doesn&apos;t exist, or it belongs to someone else.</p>
          <Link href="/projects" className="mt-4 inline-block text-accent hover:underline">
            All projects
          </Link>
        </div>
      </AppShell>
    );
  }

  const project = data?.project;
  return (
    <AppShell title={project?.name ?? "Project"}>
      <div className="mx-auto max-w-6xl px-5 py-8">
        <Link href="/projects" className="inline-flex items-center gap-1.5 text-sm text-white/55 hover:text-white">
          <ArrowLeft className="size-4" /> All projects
        </Link>
        {!project ? (
          <div className="mt-6 space-y-3" aria-busy="true">
            <div className="skeleton h-10 w-1/3 rounded-lg" />
            <div className="skeleton h-40 rounded-xl" />
          </div>
        ) : (
          <div className="mt-4 grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px]">
            <div className="min-w-0">
              <div className="flex items-start gap-3">
                <h1 className="min-w-0 flex-1 font-display text-3xl tracking-tight text-white sm:text-4xl">{project.name}</h1>
                <button
                  onClick={() => void patch({ starred: !project.starred })}
                  className="rounded-lg p-2 text-white/50 hover:bg-white/10 hover:text-white"
                  aria-label={project.starred ? "Unstar project" : "Star project"}
                  aria-pressed={project.starred}
                >
                  <Star className={cn("size-5", project.starred && "fill-accent text-accent")} />
                </button>
              </div>
              {project.description && <p className="mt-2 text-white/60">{project.description}</p>}

              <Link
                href={`/chat?project=${project.id}`}
                className="mt-6 flex items-center gap-3 rounded-2xl border border-white/10 bg-ink-850 px-4 py-4 text-white/50 shadow-float hover:border-white/20"
              >
                <Plus className="size-5 shrink-0 text-accent" />
                Start a new chat in this project
              </Link>

              <h2 className="mt-8 text-sm font-medium text-white/60">Chats in this project</h2>
              {data.conversations.length === 0 ? (
                <p className="mt-2 text-sm text-white/45">No chats yet. Start one above, or move a chat here from its menu in the sidebar.</p>
              ) : (
                <ul className="mt-2 divide-y divide-white/[0.07] border-y border-white/[0.07]">
                  {data.conversations.map((c) => (
                    <li key={c.id}>
                      <Link href={`/chat/${c.id}`} className="block px-1 py-3 hover:bg-white/[0.03]">
                        <span className="block truncate text-white">{c.title}</span>
                        <span className="text-xs text-white/45">Last message {c.updated_at ? timeAgo(c.updated_at) : "—"}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <aside className="space-y-4">
              <section className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
                <h2 className="font-medium text-white">Instructions</h2>
                <p className="mt-0.5 text-xs text-white/50">How every chat in this project should answer.</p>
                <textarea
                  value={instructions}
                  onChange={(e) => setInstructions(e.target.value)}
                  maxLength={8000}
                  rows={5}
                  aria-label="Project instructions"
                  placeholder="For example: I'm writing my thesis on river ecology. Use British English and cite the file you use."
                  className="mt-3 w-full resize-y rounded-lg border border-white/10 bg-ink-850 px-3 py-2 text-sm text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
                />
                <button
                  onClick={() => void saveInstructions()}
                  disabled={savingInstructions || instructions === project.instructions}
                  className="bg-brand mt-2 rounded-lg px-3 py-1.5 text-sm font-medium text-ink-950 disabled:opacity-40"
                >
                  {savingInstructions ? "Saving…" : "Save"}
                </button>
              </section>

              <section className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
                <div className="flex items-center justify-between">
                  <h2 className="font-medium text-white">Knowledge</h2>
                  <span className="text-xs text-white/40">{data.docs.length} / 30</span>
                </div>
                <p className="mt-0.5 text-xs text-white/50">Files every chat here can read: PDFs, docs, notes, code.</p>
                <div className="mt-3 flex gap-2">
                  <button
                    onClick={() => fileInput.current?.click()}
                    disabled={uploading}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1.5 text-sm text-white/85 hover:border-white/30 disabled:opacity-50"
                  >
                    {uploading ? <Loader2 className="size-4 animate-spin" /> : <Upload className="size-4" />} Add files
                  </button>
                  <button onClick={() => setPasting(true)} className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1.5 text-sm text-white/85 hover:border-white/30">
                    <FileText className="size-4" /> Add text
                  </button>
                  <input ref={fileInput} type="file" multiple accept={UPLOAD_ACCEPT} className="hidden" onChange={(e) => void addFiles(e.target.files)} />
                </div>
                {data.docs.length > 0 && (
                  <ul className="mt-3 space-y-1">
                    {data.docs.map((d) => (
                      <li key={d.id} className="group flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-white/[0.04]">
                        <FileText className="size-4 shrink-0 text-white/40" />
                        <span className="min-w-0 flex-1 truncate text-sm text-white/85">{d.name}</span>
                        <span className="text-xs text-white/35">{formatBytes(d.size)}</span>
                        <button onClick={() => void removeDoc(d.id)} className="rounded p-1 text-white/40 hover:bg-white/10 hover:text-rose" aria-label={`Remove ${d.name}`}>
                          <Trash2 className="size-3.5" />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="rounded-xl border border-white/[0.08] p-4">
                {confirmDelete ? (
                  <div>
                    <p className="text-sm text-white/80">Delete this project and its files? Its chats stay in your chat list.</p>
                    <div className="mt-2 flex gap-2">
                      <button onClick={() => void deleteProject()} className="rounded-lg bg-rose px-3 py-1.5 text-sm font-medium text-white">
                        Delete project
                      </button>
                      <button onClick={() => setConfirmDelete(false)} className="rounded-lg px-3 py-1.5 text-sm text-white/70 hover:bg-white/[0.06]">
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <button onClick={() => setConfirmDelete(true)} className="inline-flex items-center gap-1.5 text-sm text-rose hover:underline">
                    <Trash2 className="size-4" /> Delete project
                  </button>
                )}
              </section>
            </aside>
          </div>
        )}
      </div>

      {pasting && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4" onClick={() => setPasting(false)}>
          <form onSubmit={addText} onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-labelledby="paste-title" className="glass-strong w-full max-w-xl rounded-2xl p-6">
            <div className="flex items-center justify-between">
              <h2 id="paste-title" className="font-display text-2xl text-white">
                Add text content
              </h2>
              <button type="button" onClick={() => setPasting(false)} className="rounded-md p-1 text-white/50 hover:bg-white/10" aria-label="Close">
                <X className="size-4" />
              </button>
            </div>
            <input
              value={pasteName}
              onChange={(e) => setPasteName(e.target.value)}
              placeholder="Title"
              aria-label="Title"
              maxLength={200}
              className="mt-4 w-full rounded-lg border border-white/10 bg-ink-850 px-3 py-2 text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
            />
            <textarea
              autoFocus
              value={pasteText}
              onChange={(e) => setPasteText(e.target.value)}
              rows={10}
              aria-label="Content"
              placeholder="Paste notes, an article, code…"
              className="mt-3 w-full resize-y rounded-lg border border-white/10 bg-ink-850 px-3 py-2 font-mono text-sm text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={() => setPasting(false)} className="rounded-lg px-3.5 py-2 text-sm text-white/70 hover:bg-white/[0.06]">
                Cancel
              </button>
              <button disabled={!pasteText.trim()} className="bg-brand rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950 disabled:opacity-40">
                Add to project
              </button>
            </div>
          </form>
        </div>
      )}
    </AppShell>
  );
}
