"use client";
import { Flag } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { usePlans } from "@/lib/billing";
import { cn, formatCredits, timeAgo } from "@/lib/format";
import type { AdminUser } from "./types";
import { adminAction, Badge, Btn, ErrorNote, inputClass, Panel, RefreshButton, useAdminResource } from "./ui";

/**
 * Forms that open under a row span the whole (horizontally scrolling) table. Sticky + a width
 * capped to the viewport keeps them in view on narrow screens instead of scrolling the table.
 */
const INLINE_FORM = "sticky left-4 flex w-[min(100%,calc(100vw-7rem))] flex-wrap items-center gap-2";

export function UsersTab() {
  const plans = usePlans();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [guests, setGuests] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [query]);

  const path = `/admin/users?limit=200${search ? `&q=${encodeURIComponent(search)}` : ""}${guests ? "&guests=true" : ""}`;
  const { data, setData, error, loading, reload } = useAdminResource<{ users: AdminUser[] }>(path);

  function patch(id: string, change: Partial<AdminUser>) {
    setData((d) => (d ? { users: d.users.map((u) => (u.id === id ? { ...u, ...change } : u)) } : d));
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Users</h1>
        <span className="ml-auto" />
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by email" aria-label="Search users by email" className={cn(inputClass, "w-72")} />
        <label className="flex items-center gap-2 text-sm text-white/60">
          <input type="checkbox" checked={guests} onChange={(e) => setGuests(e.target.checked)} className="accent-accent" />
          Include guests
        </label>
      </div>
      <ErrorNote message={error} />
      <Panel className={cn("overflow-hidden p-0 sm:p-0 transition-opacity", loading && data && "opacity-70")}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[920px] text-left text-sm">
            <thead className="border-b border-white/[0.06] text-xs text-white/45">
              <tr>
                <th className="px-4 py-3 font-medium">User</th>
                <th className="px-3 py-3 font-medium">Plan</th>
                <th className="px-3 py-3 text-right font-medium">Credits</th>
                <th className="px-3 py-3 text-right font-medium">Requests</th>
                <th className="px-3 py-3 font-medium">Joined</th>
                <th className="px-3 py-3 font-medium">Signup IP</th>
                <th className="px-4 py-3 font-medium">Abuse flag</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.05]">
              {data?.users.map((u) => (
                <UserRow key={u.id} user={u} planIds={plans.plans.map((p) => p.id)} onPatch={(change) => patch(u.id, change)} />
              ))}
              {data && data.users.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-white/45">
                    No users found.
                  </td>
                </tr>
              )}
              {!data && !error && (
                <tr>
                  <td colSpan={7} className="p-4">
                    <div className="skeleton h-24 rounded-xl" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

function UserRow({ user, planIds, onPatch }: { user: AdminUser; planIds: string[]; onPatch: (change: Partial<AdminUser>) => void }) {
  const [adjusting, setAdjusting] = useState(false);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [flagging, setFlagging] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  async function adjust(e: React.FormEvent) {
    e.preventDefault();
    const value = Math.trunc(Number(amount));
    if (!value) return;
    setBusy(true);
    const res = await adminAction(
      () => api<{ credits: number }>(`/admin/users/${user.id}/credits`, { json: { amount: value, note: note.trim() } }),
      `${value > 0 ? "Added" : "Removed"} ${formatCredits(Math.abs(value))} credits`,
    );
    setBusy(false);
    if (res) {
      onPatch({ credits: res.credits });
      setAdjusting(false);
      setAmount("");
      setNote("");
    }
  }

  async function setPlan(planId: string) {
    const res = await adminAction(() => api<{ plan_id: string }>(`/admin/users/${user.id}/plan`, { json: { plan_id: planId } }), `Plan set to ${planId}`);
    if (res) onPatch({ plan_id: res.plan_id });
  }

  // The reason is typed into an inline form: window.prompt() is blocked in some embedded browsers.
  async function setFlag(flag: string | null) {
    setBusy(true);
    const res = await adminAction(() => api<{ abuse_flag: string | null }>(`/admin/users/${user.id}/flag`, { json: { flag } }), flag ? "Account flagged" : "Flag cleared");
    setBusy(false);
    if (res) {
      onPatch({ abuse_flag: res.abuse_flag });
      setFlagging(false);
      setReason("");
    }
  }

  return (
    <>
      <tr className={cn(user.abuse_flag && "bg-rose/[0.04]")}>
        <td className="px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-medium text-white">{user.email ?? `Guest ${user.id.slice(0, 6)}`}</span>
            {user.is_admin && <Badge tone="cyan">admin</Badge>}
            {user.is_guest && <Badge>guest</Badge>}
          </div>
          {user.name && <div className="text-xs text-white/40">{user.name}</div>}
        </td>
        <td className="px-3 py-2.5">
          <select value={user.plan_id} onChange={(e) => void setPlan(e.target.value)} aria-label={`Plan for ${user.email ?? "guest"}`} disabled={user.is_guest} className={cn(inputClass, "py-1 capitalize")}>
            {planIds.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </td>
        <td className="px-3 py-2.5 text-right tabular-nums">
          <span className="text-white/85">{formatCredits(user.credits)}</span>
          <button onClick={() => setAdjusting((v) => !v)} className="ml-2 text-xs text-accent hover:underline" aria-expanded={adjusting}>
            adjust
          </button>
        </td>
        <td className="px-3 py-2.5 text-right tabular-nums text-white/70">
          {user.tasks}
          {user.streak_days > 1 && <span className="ml-1 text-xs text-white/35">· {user.streak_days}d streak</span>}
        </td>
        <td className="px-3 py-2.5 text-white/55">{timeAgo(user.created_at)}</td>
        <td className="px-3 py-2.5 font-mono text-xs text-white/45">{user.signup_ip ?? "–"}</td>
        <td className="px-4 py-2.5">
          <div className="flex items-center gap-2">
            {user.abuse_flag && <span className="max-w-48 truncate text-xs text-rose" title={user.abuse_flag}>{user.abuse_flag}</span>}
            <button
              onClick={() => (user.abuse_flag ? void setFlag(null) : setFlagging((v) => !v))}
              disabled={busy}
              aria-expanded={user.abuse_flag ? undefined : flagging}
              className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs", user.abuse_flag ? "border-white/15 text-white/60" : "border-rose/30 text-rose/80 hover:bg-rose/10")}
            >
              <Flag className="size-3" /> {user.abuse_flag ? "Clear flag" : "Flag"}
            </button>
          </div>
        </td>
      </tr>
      {adjusting && (
        <tr>
          <td colSpan={7} className="bg-white/[0.02] px-4 py-3">
            <form onSubmit={adjust} className={INLINE_FORM}>
              <span className="text-sm text-white/60">Adjust credits for {user.email ?? "this guest"}:</span>
              <input
                type="number"
                inputMode="numeric"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                placeholder="+100 or -50"
                aria-label="Credit amount"
                className={cn(inputClass, "w-32")}
              />
              <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (shown in their history)" aria-label="Note" maxLength={200} className={cn(inputClass, "min-w-0 flex-1")} />
              <Btn type="submit" tone="primary" disabled={busy || !Math.trunc(Number(amount))}>
                {busy ? "Saving…" : "Apply"}
              </Btn>
              <Btn onClick={() => setAdjusting(false)}>Cancel</Btn>
            </form>
          </td>
        </tr>
      )}
      {flagging && !user.abuse_flag && (
        <tr>
          <td colSpan={7} className="bg-rose/[0.03] px-4 py-3">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (reason.trim()) void setFlag(reason.trim());
              }}
              className={INLINE_FORM}
            >
              <label htmlFor={`flag-${user.id}`} className="text-sm text-white/60">
                Reason for flagging {user.email ?? "this guest"}
              </label>
              <input
                id={`flag-${user.id}`}
                autoFocus
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="For example: bulk signups from one IP"
                maxLength={120}
                className={cn(inputClass, "min-w-0 flex-1")}
              />
              <Btn type="submit" tone="danger" disabled={busy || !reason.trim()}>
                {busy ? "Saving…" : "Flag account"}
              </Btn>
              <Btn onClick={() => setFlagging(false)}>Cancel</Btn>
              <p className="w-full text-xs text-white/40">Their requests are blocked until you clear the flag. Only admins see the reason.</p>
            </form>
          </td>
        </tr>
      )}
    </>
  );
}
