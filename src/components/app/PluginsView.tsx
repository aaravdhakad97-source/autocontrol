"use client";
/**
 * Plugins: everything that extends what the models can do.
 *   Skills  packaged know-how, picked automatically per message or called as /name
 *   GitHub  public repositories the engine reads when you attach one to a message
 *   Apps    the member's own apps (MCP servers), used whenever a request needs them
 *   Tools   the built-in tools that run before every answer (web search, links, calculator, clock)
 */
import {
  Blocks, BookOpen, Calculator, Clock, Download, ExternalLink, GitBranch, Globe, Link2, Loader2, Plus, Puzzle, RefreshCw,
  Sparkles, Star, TerminalSquare, Trash2, Wrench, X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  addRepo, createSkill, deleteRepo, deleteSkill, importSkill, loadRepos, loadSkills, syncRepo, toggleBuiltinSkill, updateSkill,
} from "@/lib/addons";
import { cn, timeAgo } from "@/lib/format";
import { loadPlugins, setPlugin, type PluginInfo, type PluginsResponse } from "@/lib/plugins";
import { toast } from "@/lib/toast";
import type { RepoInfo, SkillInfo } from "@/lib/types";
import { AppShell, PageHeader } from "./AppShell";
import { AppsTab } from "./AppsTab";
import { errorText, field, Switch } from "./controls";

type Tab = "skills" | "github" | "apps" | "tools";
const TABS: { id: Tab; label: string; icon: typeof Puzzle }[] = [
  { id: "apps", label: "Apps", icon: Blocks },
  { id: "skills", label: "Skills", icon: Sparkles },
  { id: "github", label: "GitHub", icon: GitBranch },
  { id: "tools", label: "Tools", icon: Wrench },
];

export function PluginsView() {
  const [tab, setTab] = useState<Tab>("apps");
  useEffect(() => {
    const fromHash = window.location.hash.replace("#", "") as Tab;
    if (TABS.some((t) => t.id === fromHash)) setTab(fromHash);
  }, []);
  function choose(next: Tab) {
    setTab(next);
    window.history.replaceState(null, "", `#${next}`);
  }

  return (
    <AppShell title="Plugins">
      <div className="mx-auto max-w-5xl px-5 py-10">
        <PageHeader title="Plugins" sub="Connect your apps, teach Lumisk new skills and give it your code." />
        <div role="tablist" aria-label="Plugin types" className="mt-6 flex gap-1 overflow-x-auto overflow-y-hidden border-b border-white/[0.07]">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => choose(t.id)}
              className={cn(
                "inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm whitespace-nowrap",
                tab === t.id ? "border-accent text-white" : "border-transparent text-white/55 hover:text-white",
              )}
            >
              <t.icon className="size-4" /> {t.label}
            </button>
          ))}
        </div>
        <div className="mt-6">
          {tab === "skills" && <SkillsTab />}
          {tab === "github" && <GitHubTab />}
          {tab === "apps" && <AppsTab />}
          {tab === "tools" && <ToolsTab />}
        </div>
      </div>
    </AppShell>
  );
}

/* ------------------------------------------------------------------ Skills */
function SkillsTab() {
  const [data, setData] = useState<{ builtin: SkillInfo[]; custom: SkillInfo[] } | null>(null);
  const [editing, setEditing] = useState<SkillInfo | "new" | null>(null);
  const [importUrl, setImportUrl] = useState("");
  const [importing, setImporting] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

  const reload = useCallback(() => loadSkills().then(setData).catch(() => setData({ builtin: [], custom: [] })), []);
  useEffect(() => void reload(), [reload]);

  async function toggle(skill: SkillInfo) {
    try {
      if (skill.builtin) await toggleBuiltinSkill(skill.slug, !skill.enabled);
      else if (skill.id) await updateSkill(skill.id, { enabled: !skill.enabled });
      await reload();
    } catch (err) {
      toast(errorText(err, "Couldn't save that change."), "error");
    }
  }

  async function doImport(e: React.FormEvent) {
    e.preventDefault();
    if (!importUrl.trim()) return;
    setImporting(true);
    try {
      const res = await importSkill(importUrl.trim());
      toast(`Imported “${res.skill.name}”. Call it with /${res.skill.slug}.`, "success");
      setImportUrl("");
      await reload();
    } catch (err) {
      toast(errorText(err, "Couldn't import that skill."), "error");
    } finally {
      setImporting(false);
    }
  }

  async function remove(skill: SkillInfo) {
    if (!skill.id || !window.confirm(`Delete the skill “${skill.name}”? This can't be undone.`)) return;
    try {
      await deleteSkill(skill.id);
      await reload();
    } catch (err) {
      toast(errorText(err, "Couldn't delete that skill."), "error");
    }
  }

  const row = (s: SkillInfo) => (
    <li key={s.builtin ? s.slug : s.id} className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
      <div className="flex items-start gap-3">
        <Sparkles className={cn("mt-0.5 size-4 shrink-0", s.enabled ? "text-accent" : "text-white/30")} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-white">{s.name}</span>
            <code className="rounded bg-white/[0.06] px-1.5 py-px text-[11.5px] text-white/55">/{s.slug}</code>
            {s.source_url && (
              <a href={s.source_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-[11.5px] text-white/40 hover:text-white">
                source <ExternalLink className="size-3" />
              </a>
            )}
          </div>
          <p className="mt-1 text-sm text-white/55">{s.description}</p>
          <button onClick={() => setOpen(open === s.slug ? null : s.slug)} className="mt-1.5 text-xs text-white/40 hover:text-white">
            {open === s.slug ? "Hide instructions" : "Show instructions"}
          </button>
          {open === s.slug && <pre className="mt-2 max-h-64 overflow-auto rounded-lg bg-white/[0.04] p-3 text-xs whitespace-pre-wrap text-white/65">{s.instructions}</pre>}
        </div>
        <div className="flex items-center gap-1">
          {!s.builtin && (
            <>
              <button onClick={() => setEditing(s)} className="rounded-md px-2 py-1 text-xs text-white/55 hover:bg-white/[0.06] hover:text-white">
                Edit
              </button>
              <button onClick={() => void remove(s)} className="rounded-md p-1.5 text-white/45 hover:bg-white/[0.06] hover:text-rose" aria-label={`Delete ${s.name}`}>
                <Trash2 className="size-4" />
              </button>
            </>
          )}
          <Switch on={s.enabled} label={`${s.name} on or off`} onToggle={() => void toggle(s)} />
        </div>
      </div>
    </li>
  );

  return (
    <div className="space-y-8">
      <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-4 text-sm text-white/60">
        Skills are packaged know-how. For every message the engine picks the skills that fit (at most two) and the models follow
        them. To use one on purpose, start your message with its name, like <code className="text-white/80">/code-review</code>.
      </div>

      <section>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="font-medium text-white">Your skills</h2>
            <p className="text-sm text-white/50">Write your own, or import a SKILL.md from GitHub.</p>
          </div>
          <button onClick={() => setEditing("new")} className="bg-brand inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950">
            <Plus className="size-4" /> New skill
          </button>
        </div>
        <form onSubmit={doImport} className="mt-4 flex flex-col gap-2 sm:flex-row">
          <label className="sr-only" htmlFor="skill-import">
            Link to a SKILL.md on GitHub
          </label>
          <input
            id="skill-import"
            value={importUrl}
            onChange={(e) => setImportUrl(e.target.value)}
            placeholder="https://github.com/owner/repo/blob/main/skills/my-skill/SKILL.md"
            className={cn(field, "mt-0 flex-1")}
          />
          <button disabled={importing || !importUrl.trim()} className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-white/15 px-3.5 py-2 text-sm text-white/85 hover:border-white/30 disabled:opacity-40">
            {importing ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />} Import
          </button>
        </form>
        {data === null ? (
          <div className="skeleton mt-4 h-20 rounded-xl" />
        ) : data.custom.length === 0 ? (
          <p className="mt-4 rounded-xl border border-dashed border-white/15 px-4 py-6 text-center text-sm text-white/50">
            No skills of your own yet. A skill can be your brand voice, your team's code style, a report format…
          </p>
        ) : (
          <ul className="mt-4 space-y-2">{data.custom.map(row)}</ul>
        )}
      </section>

      <section>
        <h2 className="font-medium text-white">Built-in skills</h2>
        <p className="text-sm text-white/50">On by default. Switch off any you don't want the engine to use.</p>
        {data === null ? <div className="skeleton mt-4 h-40 rounded-xl" /> : <ul className="mt-4 space-y-2">{data.builtin.map(row)}</ul>}
      </section>

      {editing && <SkillEditor skill={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => void reload()} />}
    </div>
  );
}

function SkillEditor({ skill, onClose, onSaved }: { skill: SkillInfo | null; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(skill?.name ?? "");
  const [description, setDescription] = useState(skill?.description ?? "");
  const [instructions, setInstructions] = useState(skill?.instructions ?? "");
  const [saving, setSaving] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      if (skill?.id) await updateSkill(skill.id, { name, description, instructions });
      else await createSkill({ name, description, instructions });
      onSaved();
      onClose();
    } catch (err) {
      toast(errorText(err, "Couldn't save the skill."), "error");
      setSaving(false);
    }
  }

  const valid = name.trim().length >= 2 && description.trim().length >= 10 && instructions.trim().length >= 20;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4" onClick={() => !saving && onClose()}>
      <form onSubmit={save} onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-labelledby="skill-title" className="glass-strong max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl p-6">
        <div className="flex items-center justify-between">
          <h2 id="skill-title" className="font-display text-2xl text-white">
            {skill ? "Edit skill" : "New skill"}
          </h2>
          <button type="button" onClick={onClose} className="rounded-md p-1 text-white/50 hover:bg-white/10" aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        <label className="mt-5 block text-sm text-white/75" htmlFor="skill-name">
          Name
        </label>
        <input id="skill-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="Acme brand voice" className={field} />
        <label className="mt-4 block text-sm text-white/75" htmlFor="skill-description">
          When should it be used?
        </label>
        <input
          id="skill-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          maxLength={400}
          placeholder="Writing marketing copy, emails or social posts for Acme"
          className={field}
        />
        <p className="mt-1 text-xs text-white/40">The engine matches messages against these words to decide when to use the skill.</p>
        <label className="mt-4 block text-sm text-white/75" htmlFor="skill-instructions">
          Instructions
        </label>
        <textarea
          id="skill-instructions"
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          maxLength={8000}
          rows={10}
          placeholder={"- Short, warm sentences. No jargon.\n- Always end with one clear call to action.\n- Our product names: …"}
          className={cn(field, "resize-y font-mono text-[13px]")}
        />
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg px-3.5 py-2 text-sm text-white/70 hover:bg-white/[0.06]">
            Cancel
          </button>
          <button disabled={!valid || saving} className="bg-brand rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950 disabled:opacity-40">
            {saving ? "Saving…" : "Save skill"}
          </button>
        </div>
      </form>
    </div>
  );
}

/* ------------------------------------------------------------------ GitHub */
function GitHubTab() {
  const [repos, setRepos] = useState<RepoInfo[] | null>(null);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const reload = useCallback(() => loadRepos().then((r) => setRepos(r.repos)).catch(() => setRepos([])), []);
  useEffect(() => void reload(), [reload]);

  async function connect(e: React.FormEvent) {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy("add");
    try {
      const res = await addRepo(url.trim());
      toast(`Connected ${res.repo.full_name} (${res.repo.files} files).`, "success");
      setUrl("");
      await reload();
    } catch (err) {
      toast(errorText(err, "Couldn't connect that repository."), "error");
    } finally {
      setBusy(null);
    }
  }

  async function act(repo: RepoInfo, action: "sync" | "delete") {
    if (action === "delete" && !window.confirm(`Disconnect ${repo.full_name}? Your chats stay.`)) return;
    setBusy(repo.id);
    try {
      if (action === "sync") await syncRepo(repo.id);
      else await deleteRepo(repo.id);
      await reload();
    } catch (err) {
      toast(errorText(err, "That didn't work."), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-4 text-sm text-white/60">
        Connect a public GitHub repository, then attach it to a message with <strong className="text-white/85">+ → GitHub</strong> in the
        chat box. The engine reads the README, the file list and the files that matter for your question. In Agent mode the agent can
        also clone it into its sandbox and run it.
      </div>
      <form onSubmit={connect} className="flex flex-col gap-2 sm:flex-row">
        <label className="sr-only" htmlFor="repo-url">
          GitHub repository
        </label>
        <input id="repo-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/owner/repo  or  owner/repo" className={cn(field, "mt-0 flex-1")} />
        <button disabled={busy === "add" || !url.trim()} className="bg-brand inline-flex items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium text-ink-950 disabled:opacity-40">
          {busy === "add" ? <Loader2 className="size-4 animate-spin" /> : <Plus className="size-4" />} Connect
        </button>
      </form>
      {repos === null ? (
        <div className="skeleton h-24 rounded-xl" />
      ) : repos.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/15 px-6 py-12 text-center">
          <GitBranch className="mx-auto size-8 text-white/30" />
          <p className="mt-3 text-white/80">No repositories yet</p>
          <p className="mt-1 text-sm text-white/50">Connect one to ask questions about its code, review it or build on it.</p>
        </div>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {repos.map((r) => (
            <li key={r.id} className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
              <div className="flex items-start gap-2">
                <GitBranch className="mt-0.5 size-4 shrink-0 text-white/45" />
                <div className="min-w-0 flex-1">
                  <a href={r.url} target="_blank" rel="noreferrer noopener" className="block truncate font-medium text-white hover:underline">
                    {r.full_name}
                  </a>
                  <p className="mt-0.5 line-clamp-2 text-sm text-white/55">{r.description || "No description"}</p>
                  <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-white/40">
                    {r.language && <span>{r.language}</span>}
                    <span className="inline-flex items-center gap-1">
                      <Star className="size-3" /> {r.stars}
                    </span>
                    <span>{r.files} files</span>
                    <span>branch {r.branch}</span>
                    {r.synced_at && <span>synced {timeAgo(r.synced_at)}</span>}
                  </p>
                </div>
              </div>
              <div className="mt-3 flex justify-end gap-1">
                <button onClick={() => void act(r, "sync")} disabled={busy === r.id} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-white/60 hover:bg-white/[0.06] hover:text-white">
                  <RefreshCw className={cn("size-3.5", busy === r.id && "animate-spin")} /> Sync
                </button>
                <button onClick={() => void act(r, "delete")} disabled={busy === r.id} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-white/60 hover:bg-white/[0.06] hover:text-rose">
                  <Trash2 className="size-3.5" /> Disconnect
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ Tools */
const TOOL_ICONS: Record<string, typeof Globe> = { web_search: Globe, web_page: Link2, calculator: Calculator, clock: Clock, code_runner: TerminalSquare };

function ToolsTab() {
  const [data, setData] = useState<PluginsResponse | null>(null);
  useEffect(() => {
    loadPlugins().then(setData).catch(() => setData(null));
  }, []);

  async function toggle(p: PluginInfo) {
    if (!data) return;
    try {
      setData(await setPlugin(p.id, !p.enabled));
    } catch (err) {
      toast(errorText(err, "Couldn't save that change."), "error");
    }
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-white/55">Tools the engine runs before the models answer, so every model gets the results, even ones without tool support.</p>
      {!data ? (
        <div className="skeleton h-40 rounded-xl" />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {data.plugins.map((p) => {
            const Icon = TOOL_ICONS[p.id] ?? BookOpen;
            const on = p.enabled && p.available;
            return (
              <li key={p.id} className="flex items-start gap-3 rounded-xl border border-white/[0.08] bg-ink-900 p-4">
                <Icon className={cn("mt-0.5 size-5 shrink-0", on ? "text-accent" : "text-white/35")} />
                <div className="min-w-0 flex-1">
                  <p className="font-medium text-white">{p.name}</p>
                  <p className="mt-0.5 text-sm text-white/55">{p.description}</p>
                  {!p.available && p.reason && <p className="mt-1 text-xs text-amber/80">{p.reason}</p>}
                </div>
                <Switch on={on} label={`${p.name} on or off`} disabled={!data.editable || !p.available} onToggle={() => void toggle(p)} />
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
