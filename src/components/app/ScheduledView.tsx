"use client";
/** Scheduled: tasks Lumisk does by itself at set times, each with a chat that shows what it did. */
import { CalendarClock, Loader2, Pencil, Play, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { cn, timeAgo } from "@/lib/format";
import { addRoutine, changeRoutine, deleteRoutine, loadRoutines, runRoutine, switchRoutine, type Every, type Routine, type RoutineBody } from "@/lib/routines";
import { useSession } from "@/lib/session";
import { toast } from "@/lib/toast";
import { useWhileVisible } from "@/lib/useWhileVisible";
import { AppShell, PageHeader } from "./AppShell";
import { errorText, field, FormDialog, primaryButton, quietButton, Switch } from "./controls";

const WORKING = "Working on it…";
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const EVERY: { id: Every; label: string }[] = [
  { id: "day", label: "Every day" },
  { id: "weekday", label: "Every weekday" },
  { id: "week", label: "Every week" },
  { id: "hour", label: "Every hour" },
  { id: "once", label: "Once" },
];

const IDEAS: { name: string; prompt: string; every: Every; at: string }[] = [
  { name: "Morning briefing", prompt: "Search the web for today's most important news and give me the five that matter, one line each with a link.", every: "weekday", at: "08:00" },
  { name: "Inbox check", prompt: "Look through my unread email. List what needs an answer from me and draft a short reply for each.", every: "weekday", at: "09:00" },
  { name: "Weekly video idea", prompt: "Find what people in my field are talking about this week and write a script for a 45 second video about the best topic.", every: "week", at: "10:00" },
];

function localTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function blank(): RoutineBody {
  let tz = "UTC";
  try {
    tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    /* keep UTC */
  }
  return { name: "", prompt: "", every: "day", at: "09:00", day: 0, date: "", tz };
}

export function ScheduledView() {
  const { user } = useSession();
  const member = Boolean(user && !user.is_guest);
  const [routines, setRoutines] = useState<Routine[] | null>(null);
  const [failed, setFailed] = useState("");
  const [editing, setEditing] = useState<{ id: string | null; body: RoutineBody } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const reload = useCallback(
    () =>
      loadRoutines()
        .then((r) => {
          setRoutines(r.routines);
          setFailed("");
        })
        .catch((err) => setFailed(errorText(err, "Couldn't load your scheduled tasks."))),
    [],
  );
  useEffect(() => {
    if (member) void reload();
  }, [member, reload]);

  // While one is running, look again every few seconds.
  const working = Boolean(routines?.some((r) => r.last_status === WORKING));
  useWhileVisible(() => void reload(), 5_000, working);

  async function act(r: Routine, action: "run" | "switch" | "delete") {
    if (action === "delete" && !window.confirm(`Delete “${r.name}”? The chats it made stay.`)) return;
    setBusy(r.id);
    try {
      if (action === "run") await runRoutine(r.id);
      else if (action === "switch") await switchRoutine(r.id, !r.enabled);
      else await deleteRoutine(r.id);
      await reload();
    } catch (err) {
      toast(errorText(err, "That didn't work."), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <AppShell title="Scheduled">
      <div className="mx-auto max-w-4xl px-5 py-10">
        <PageHeader
          title="Scheduled"
          sub="Tasks Lumisk does by itself, at the times you choose."
          action={
            <button onClick={() => setEditing({ id: null, body: blank() })} className={primaryButton}>
              <Plus className="size-4" /> New task
            </button>
          }
        />
        <p className="mt-5 rounded-xl border border-white/[0.08] bg-white/[0.02] px-4 py-3 text-sm leading-relaxed text-white/60">
          Tasks run while Lumisk is running on your computer. A step that needs your OK, like sending an email, is skipped if you don&apos;t
          answer within a few minutes. To let a task finish alone, switch on “Work without asking” for that app in{" "}
          <Link href="/plugins#apps" className="text-accent underline underline-offset-2">
            Plugins
          </Link>
          . You can also just ask in a chat: “every morning at 8, summarise my unread email”.
        </p>

        {failed ? (
          <p role="alert" className="mt-6 text-sm text-rose">
            {failed}{" "}
            <button onClick={() => void reload()} className="underline underline-offset-2">
              Try again
            </button>
          </p>
        ) : routines === null ? (
          <div className="skeleton mt-6 h-28 rounded-xl" />
        ) : routines.length === 0 ? (
          <div className="mt-8">
            <h2 className="flex items-center gap-2 font-medium text-white">
              <CalendarClock className="size-4 text-white/45" /> Nothing scheduled yet. Start with one of these:
            </h2>
            <ul className="mt-3 grid gap-3 sm:grid-cols-3">
              {IDEAS.map((idea) => (
                <li key={idea.name}>
                  <button
                    onClick={() => setEditing({ id: null, body: { ...blank(), ...idea } })}
                    className="flex h-full w-full flex-col rounded-xl border border-white/[0.08] bg-ink-900 p-4 text-left hover:border-white/20"
                  >
                    <span className="font-medium text-white">{idea.name}</span>
                    <span className="mt-1 text-sm text-white/55">{idea.prompt}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <ul className="mt-6 space-y-3">
            {routines.map((r) => {
              const running = r.last_status === WORKING;
              return (
                <li key={r.id} className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-white">{r.name}</p>
                      <p className="mt-0.5 text-sm text-white/70">
                        {r.when.slice(0, 1).toUpperCase() + r.when.slice(1)}
                        {r.next_run && <span className="text-white/45"> · next: {localTime(r.next_run)}</span>}
                        {!r.enabled && <span className="text-white/45"> · off</span>}
                      </p>
                      <p className="mt-2 line-clamp-2 text-sm text-white/50">{r.prompt}</p>
                      {r.last_status && (
                        <p className={cn("mt-2 flex flex-wrap items-center gap-1.5 text-xs", running || r.last_status === "Done." ? "text-white/50" : "text-amber")}>
                          {running && <Loader2 className="size-3 animate-spin" />}
                          {r.last_status}
                          {r.last_run && !running && ` ${timeAgo(r.last_run)}`}
                          {r.conversation_id && (
                            <Link href={`/chat/${r.conversation_id}`} className="text-accent underline underline-offset-2">
                              See what it did
                            </Link>
                          )}
                        </p>
                      )}
                    </div>
                    <Switch on={r.enabled} label={`${r.name} on or off`} disabled={busy === r.id} onToggle={() => void act(r, "switch")} />
                  </div>
                  <div className="mt-3 flex justify-end gap-1">
                    <button onClick={() => void act(r, "run")} disabled={busy === r.id || running} className={quietButton}>
                      <Play className="size-3.5" /> Run now
                    </button>
                    <button
                      onClick={() => setEditing({ id: r.id, body: { name: r.name, prompt: r.prompt, every: r.every, at: r.at, day: r.day, date: r.date, tz: r.tz } })}
                      className={quietButton}
                    >
                      <Pencil className="size-3.5" /> Edit
                    </button>
                    <button onClick={() => void act(r, "delete")} disabled={busy === r.id} className={cn(quietButton, "hover:text-rose")}>
                      <Trash2 className="size-3.5" /> Delete
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      {editing && <RoutineDialog start={editing} onClose={() => setEditing(null)} onSaved={() => void reload()} />}
    </AppShell>
  );
}

function RoutineDialog({ start, onClose, onSaved }: { start: { id: string | null; body: RoutineBody }; onClose: () => void; onSaved: () => void }) {
  const [body, setBody] = useState(start.body);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState("");
  const set = (patch: Partial<RoutineBody>) => setBody((b) => ({ ...b, ...patch }));
  const ready = body.prompt.trim().length >= 3 && /^\d{2}:\d{2}$/.test(body.at) && (body.every !== "once" || body.date !== "");

  async function save() {
    if (!ready || saving) return;
    setSaving(true);
    setProblem("");
    try {
      if (start.id) await changeRoutine(start.id, body);
      else await addRoutine(body);
      onSaved();
      onClose();
    } catch (err) {
      setProblem(errorText(err, "Couldn't save the task."));
      setSaving(false);
    }
  }

  return (
    <FormDialog title={start.id ? "Edit task" : "New task"} busy={saving} onClose={onClose} onSubmit={() => void save()}>
      <label className="mt-5 block text-sm text-white/75" htmlFor="routine-prompt">
        What should Lumisk do?
      </label>
      <textarea
        id="routine-prompt"
        autoFocus
        rows={5}
        maxLength={4000}
        value={body.prompt}
        onChange={(e) => set({ prompt: e.target.value })}
        placeholder="Look through my unread email and list what needs an answer today."
        className={cn(field, "resize-y")}
      />
      <label className="mt-4 block text-sm text-white/75" htmlFor="routine-name">
        Name <span className="text-white/40">(optional)</span>
      </label>
      <input id="routine-name" value={body.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} className={field} />
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div>
          <label className="block text-sm text-white/75" htmlFor="routine-every">
            When
          </label>
          <select id="routine-every" value={body.every} onChange={(e) => set({ every: e.target.value as Every })} className={field}>
            {EVERY.map((e) => (
              <option key={e.id} value={e.id}>
                {e.label}
              </option>
            ))}
          </select>
        </div>
        {body.every === "week" && (
          <div>
            <label className="block text-sm text-white/75" htmlFor="routine-day">
              Day
            </label>
            <select id="routine-day" value={body.day} onChange={(e) => set({ day: Number(e.target.value) })} className={field}>
              {DAYS.map((d, i) => (
                <option key={d} value={i}>
                  {d}
                </option>
              ))}
            </select>
          </div>
        )}
        {body.every === "once" && (
          <div>
            <label className="block text-sm text-white/75" htmlFor="routine-date">
              Date
            </label>
            <input id="routine-date" type="date" value={body.date} onChange={(e) => set({ date: e.target.value })} className={field} />
          </div>
        )}
        {body.every === "hour" ? (
          <div>
            <label className="block text-sm text-white/75" htmlFor="routine-minute">
              Minutes past the hour
            </label>
            <select id="routine-minute" value={body.at.slice(3)} onChange={(e) => set({ at: `00:${e.target.value}` })} className={field}>
              {[...new Set([...Array.from({ length: 12 }, (_, i) => String(i * 5).padStart(2, "0")), body.at.slice(3)])].sort().map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <div>
            <label className="block text-sm text-white/75" htmlFor="routine-time">
              Time
            </label>
            <input id="routine-time" type="time" value={body.at} onChange={(e) => set({ at: e.target.value })} className={field} />
          </div>
        )}
      </div>
      <p className="mt-2 text-xs text-white/45">Time zone: {body.tz.replace(/_/g, " ")}</p>
      {problem && (
        <p role="alert" className="mt-3 text-sm text-rose">
          {problem}
        </p>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} disabled={saving} className="rounded-lg px-3.5 py-2 text-sm text-white/70 hover:bg-white/[0.06]">
          Cancel
        </button>
        <button disabled={!ready || saving} className={primaryButton}>
          {saving ? "Saving…" : start.id ? "Save" : "Schedule"}
        </button>
      </div>
    </FormDialog>
  );
}
