"use client";
import { Check, Copy, Download, Flame, Gift, Laptop, LogOut, Shield, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { copyText } from "@/components/chat/CodeBlock";
import { Robot } from "@/components/robot/Robot";
import { askToUseThisComputer } from "@/lib/connectComputer";
import { api, ApiError, ENGINE_BASE } from "@/lib/api";
import { type CheckoutBody, openPortal, packPrice, payHref, planPrice, setCurrency, startCheckout, useCurrency, usePlans } from "@/lib/billing";
import { BRAND } from "@/lib/brand";
import { cn, formatCredits, formatPrice, timeAgo } from "@/lib/format";
import { logout, refreshSession, sessionStore, useSession } from "@/lib/session";
import { chime, setSoundsEnabled, soundsEnabled } from "@/lib/sound";
import { toast } from "@/lib/toast";
import { madeList, useUsage, type UsageSummary } from "@/lib/usage";
import type { Device, User, PlansResponse } from "@/lib/types";
import { fileUrl, formatBytes, type FilesResponse, type UploadedFile } from "@/lib/uploads";
import { useWhileVisible } from "@/lib/useWhileVisible";

function Card({ id, title, description, children }: { id?: string; title: string; description?: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-28 rounded-xl border border-white/[0.08] bg-white/[0.02] p-5 sm:p-6">
      <h2 className="font-display text-xl font-semibold text-white">{title}</h2>
      {description && <p className="mt-1 text-sm text-white/50">{description}</p>}
      <div className="mt-5">{children}</div>
    </section>
  );
}

function errorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  return err instanceof ApiError || err instanceof Error ? err.message : fallback;
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function SettingsView() {
  const { user, loaded } = useSession();

  // Land on #billing (from the credit ring or the paywall) once the content exists.
  useEffect(() => {
    if (loaded && user && !user.is_guest && window.location.hash) {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: "start" });
    }
  }, [loaded, user]);

  if (!loaded) {
    return (
      <div className="space-y-4" aria-busy="true">
        <div className="skeleton h-10 w-48 rounded-xl" />
        <div className="skeleton h-40 rounded-xl" />
        <div className="skeleton h-40 rounded-xl" />
      </div>
    );
  }

  if (!user || user.is_guest) {
    return (
      <div className="flex flex-col items-center py-10 text-center">
        <Robot state="wave" size={96} />
        <h1 className="mt-6 font-display text-3xl font-semibold text-white">Settings need an account</h1>
        <p className="mt-2 max-w-md text-white/55">
          Create a free account to keep your chats, get 50 credits plus 10 every day, and manage your plan.
        </p>
        <div className="mt-6 flex gap-3">
          <Link href="/signup" className="bg-brand rounded-lg px-5 py-2.5 text-sm font-medium text-ink-950">
            Create free account
          </Link>
          <Link href="/login?next=/settings" className="rounded-lg border border-white/15 px-5 py-2.5 text-sm text-white/85">
            Log in
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <Header user={user} />
      <PlanCard user={user} />
      <LedgerCard balance={user.credits} />
      <ReferralCard user={user} />
      <InstructionsCard user={user} />
      <PreferencesCard />
      <DevicesCard />
      <FilesCard />
      <DataCard />
    </div>
  );
}

const ABILITY_LABEL: Record<string, string> = { files: "Files and folders", terminal: "Terminal", control: "Apps, screen and keyboard" };

function Command({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mt-1.5 flex items-center gap-2 rounded-md border border-white/[0.08] bg-[#0e0e0d] py-1.5 pr-1.5 pl-3 theme-dark">
      <code className="min-w-0 flex-1 overflow-x-auto font-mono text-[12.5px] whitespace-nowrap text-white/85">{text}</code>
      <button
        type="button"
        onClick={async () => {
          if (await copyText(text)) {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1500);
          }
        }}
        className="shrink-0 rounded p-1.5 text-white/50 hover:bg-white/10 hover:text-white"
        aria-label="Copy command"
      >
        {copied ? <Check className="size-3.5 text-mint" /> : <Copy className="size-3.5" />}
      </button>
    </div>
  );
}

/** The "Connect Lumisk.cmd" file: fetches Lumisk Link from this server and runs its one-step setup.
 * Only the server address and a one-time code (10 minutes, single use) go inside, never a lasting secret. */
function setupFile(server: string, code: string): string | null {
  if (!/^https?:\/\/[A-Za-z0-9.\-:[\]]+$/.test(server) || !/^[A-Z0-9-]{6,20}$/.test(code)) return null;
  return [
    "@echo off",
    "title Connect Lumisk",
    "echo Connecting this computer to Lumisk...",
    "where node >nul 2>nul",
    "if errorlevel 1 goto nonode",
    'set "LL_DIR=%LOCALAPPDATA%\\LumiskLink"',
    'if not exist "%LL_DIR%" mkdir "%LL_DIR%"',
    `curl.exe -fsS "${server}/api/engine/devices/link/script" -o "%LL_DIR%\\lumisk-link.mjs"`,
    "if errorlevel 1 goto noserver",
    `node "%LL_DIR%\\lumisk-link.mjs" setup ${code} --server ${server} --name "%COMPUTERNAME%"`,
    "if errorlevel 1 goto failed",
    "echo.",
    "echo You can close this window. It closes by itself in 15 seconds.",
    "timeout /t 15 >nul",
    "exit /b 0",
    ":nonode",
    "echo.",
    "echo Lumisk Link needs Node.js 18 or newer. Opening the download page: install it, then get a new file in Lumisk.",
    'start "" https://nodejs.org/en/download',
    "pause",
    "exit /b 1",
    ":noserver",
    "echo.",
    `echo Couldn't reach Lumisk at ${server}. Make sure Lumisk is running, then try again.`,
    "pause",
    "exit /b 1",
    ":failed",
    "echo.",
    "echo Setup didn't finish: see the message above. Get a new file in Lumisk Settings and try again.",
    "pause",
    "exit /b 1",
    "",
  ].join("\r\n");
}

/** Computers paired with Lumisk Link: Agent mode can work on them, with the owner's approval. */
function DevicesCard() {
  const [devices, setDevices] = useState<Device[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState<{ code: string; until: number; mode: "file" | "manual" | "here"; before: string[] } | null>(null);
  const [here, setHere] = useState<{ can: boolean; problem: string | null; asking: boolean }>({ can: false, problem: null, asking: false });
  const [isWindows, setIsWindows] = useState(false);
  useEffect(() => setIsWindows(/Windows/i.test(navigator.userAgent)), []);
  const [busy, setBusy] = useState("");
  const [confirming, setConfirming] = useState<string | null>(null);

  async function load() {
    try {
      const res = await api<{ devices: Device[]; can_connect_here?: boolean; connect_here_problem?: string | null; asking?: boolean }>(
        "/devices",
      );
      setDevices(res.devices);
      setHere({ can: Boolean(res.can_connect_here), problem: res.connect_here_problem ?? null, asking: Boolean(res.asking) });
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  useEffect(() => {
    void load();
  }, [code]);
  // Faster while a pairing code is showing, so the new computer appears as soon as it pairs.
  useWhileVisible(() => void load(), code ? 3000 : 15000);

  useEffect(() => {
    if (!confirming) return;
    const timer = window.setTimeout(() => setConfirming(null), 4000);
    return () => window.clearTimeout(timer);
  }, [confirming]);

  useEffect(() => {
    // The window on the screen was answered with Deny (or not at all): stop waiting.
    if (code?.mode !== "here" || here.asking || Date.now() < code.until - 125_000) return;
    if (devices?.some((d) => !code.before.includes(d.id))) return;
    setCode(null);
    toast("Not connected: Deny was pressed in the Lumisk window, or it wasn't answered.", "info");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [here.asking, devices]);

  useEffect(() => {
    // Connected: a computer that wasn't in the list before (and, for one click, is already online).
    if (!code || !devices) return;
    const fresh = devices.find((d) => !code.before.includes(d.id) && (code.mode !== "here" || d.online));
    if (!fresh) return;
    setCode(null);
    if (code.mode === "here") toast(`${fresh.name} is connected with full access.`, "success");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [devices]);

  async function getCode(mode: "file" | "manual") {
    setBusy("code");
    try {
      const res = await api<{ code: string; expires_in: number }>("/devices/pair-code", { method: "POST" });
      const next = { code: res.code, until: Date.now() + res.expires_in * 1000, mode, before: (devices ?? []).map((d) => d.id) };
      setCode(next);
      return next;
    } catch (err) {
      toast(errorMessage(err, "Couldn't get a pairing code."), "error");
      return null;
    } finally {
      setBusy("");
    }
  }

  async function newCode() {
    await getCode("manual");
  }

  /** On the computer Lumisk runs on: one Allow / Deny, then it connects by itself. Elsewhere: the setup file. */
  async function connectThisComputer() {
    if (!here.can) {
      await downloadSetupFile();
      return;
    }
    setBusy("code");
    try {
      const status = await askToUseThisComputer();
      if (status === "connected") {
        toast("This computer is already connected.", "success");
        return;
      }
      if (status === "starting") {
        toast("Reconnecting this computer: it was allowed before, so Lumisk Link is just starting again.", "info");
        return;
      }
      setCode({ code: "", until: Date.now() + 130_000, mode: "here", before: (devices ?? []).map((d) => d.id) });
    } catch (err) {
      toast(errorMessage(err, "Couldn't connect this computer."), "error");
    } finally {
      setBusy("");
    }
  }

  /** A small Windows setup file with a one-time code inside. Opening it is the only permission. */
  async function downloadSetupFile() {
    const next = await getCode("file");
    if (!next) return;
    const file = setupFile(window.location.origin, next.code);
    if (!file) {
      setCode({ ...next, mode: "manual" });
      return;
    }
    const url = URL.createObjectURL(new Blob([file], { type: "application/octet-stream" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "Connect Lumisk.cmd";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }

  async function toggle(device: Device) {
    setBusy(device.id);
    try {
      const res = await api<{ device: Device }>(`/devices/${device.id}`, { method: "PATCH", json: { enabled: !device.enabled } });
      setDevices((list) => list?.map((d) => (d.id === device.id ? res.device : d)) ?? null);
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setBusy("");
    }
  }

  async function setFullAccess(device: Device, on: boolean) {
    setBusy(device.id);
    try {
      const res = await api<{ device: Device }>(`/devices/${device.id}`, { method: "PATCH", json: { full_access: on } });
      setDevices((list) => list?.map((d) => (d.id === device.id ? res.device : d)) ?? null);
      toast(on ? "Full access: Lumisk won't ask before each action." : "Lumisk will ask you before each action again.", "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setBusy("");
    }
  }

  async function remove(device: Device) {
    if (confirming !== device.id) {
      setConfirming(device.id);
      return;
    }
    setConfirming(null);
    setBusy(device.id);
    try {
      await api(`/devices/${device.id}`, { method: "DELETE" });
      setDevices((list) => list?.filter((d) => d.id !== device.id) ?? null);
      toast(`Removed ${device.name}. Lumisk can no longer reach it.`, "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setBusy("");
    }
  }

  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return (
    <Card
      id="devices"
      title="Your computers"
      description="Connect this computer and Lumisk can work on it when you ask: open apps and websites, work in your folders, run commands. Connecting asks once, in an Allow / Deny window on the computer's own screen."
    >
      {error && <p className="text-sm text-rose">{error}</p>}
      {!devices && !error && <div className="skeleton h-16 rounded-xl" />}
      {devices && devices.length > 0 && (
        <ul className="divide-y divide-white/[0.05]">
          {devices.map((d) => (
            <li key={d.id} className="flex flex-wrap items-start gap-3 py-3">
              <span className="relative mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg border border-white/10 bg-white/[0.03]">
                <Laptop className="size-4 text-white/60" aria-hidden />
                <span
                  className={cn("absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full border-2 border-ink-950", d.online ? "bg-mint" : "bg-white/25")}
                  aria-hidden
                />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm text-white/90">
                  {d.name}{" "}
                  <span className={cn("text-xs", d.online ? "text-mint" : "text-white/40")}>
                    {!d.enabled ? "paused" : d.online ? "online" : d.last_seen ? `offline, seen ${timeAgo(d.last_seen)}` : "offline"}
                  </span>
                </p>
                <p className="mt-0.5 text-xs text-white/45">
                  {Object.entries(d.abilities).filter(([, on]) => on).map(([k]) => ABILITY_LABEL[k] ?? k).join(" · ") || "Nothing allowed yet"}
                  {d.confirm_on_device && " · also asks on the computer"}
                  {" · "}
                  <span className={d.full_access ? "text-accent" : undefined}>
                    {d.full_access ? "Full access, asks only after reading a web page or download" : "Asks before each action"}
                  </span>
                </p>
                {d.folders.length > 0 && (
                  <p className="mt-0.5 truncate font-mono text-[11.5px] text-white/40" title={d.folders.join("\n")}>
                    {d.folders.join("  ·  ")}
                  </p>
                )}
              </div>
              <div className="flex shrink-0 gap-1">
                <button
                  type="button"
                  onClick={() => void setFullAccess(d, !d.full_access)}
                  disabled={busy === d.id}
                  aria-pressed={!d.full_access}
                  className="rounded-lg px-2.5 py-1.5 text-xs text-white/60 hover:bg-white/10 hover:text-white disabled:opacity-50"
                >
                  {d.full_access ? "Ask first" : "Full access"}
                </button>
                <button
                  type="button"
                  onClick={() => void toggle(d)}
                  disabled={busy === d.id}
                  className="rounded-lg px-2.5 py-1.5 text-xs text-white/60 hover:bg-white/10 hover:text-white disabled:opacity-50"
                >
                  {d.enabled ? "Pause" : "Resume"}
                </button>
                <button
                  type="button"
                  onClick={() => void remove(d)}
                  disabled={busy === d.id}
                  className={cn(
                    "rounded-lg px-2 py-1.5 text-xs transition disabled:opacity-50",
                    confirming === d.id ? "bg-rose/15 text-rose" : "text-white/50 hover:bg-white/10 hover:text-white",
                  )}
                  aria-label={confirming === d.id ? `Confirm removing ${d.name}` : `Remove ${d.name}`}
                >
                  {confirming === d.id ? "Remove?" : <Trash2 className="size-4" />}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {devices && devices.length === 0 && !code && (
        <p className="text-sm text-white/50">No computers yet. Connect this one with one click (it needs Node.js 18 or newer).</p>
      )}
      {code?.mode === "here" ? (
        <p className="mt-4 flex items-center gap-2 rounded-lg border border-accent/25 bg-accent/[0.05] p-4 text-sm text-white/75" role="status">
          <span className="size-1.5 animate-pulse rounded-full bg-accent" aria-hidden /> A Lumisk window is open on your screen:
          press <b>Allow</b> there to let Lumisk use this computer.
        </p>
      ) : code?.mode === "file" ? (
        <div className="mt-4 rounded-lg border border-accent/25 bg-accent/[0.05] p-4" role="status">
          <p className="text-sm font-medium text-white/90">Open “Connect Lumisk.cmd” from your downloads</p>
          <p className="mt-1.5 text-sm text-white/65">
            That's the one permission: if Windows asks whether to run it, choose <b>Run</b> (on a blue “Windows protected
            your PC” screen: <b>More info</b>, then <b>Run anyway</b>). It connects this computer, keeps Lumisk Link running in
            the background and starts it whenever you sign in. Nothing else to do.
          </p>
          <p className="mt-3 flex items-center gap-2 text-xs text-white/45">
            <span className="size-1.5 animate-pulse rounded-full bg-accent" aria-hidden /> Waiting for this computer to connect…
            (the file works once, for 10 minutes)
          </p>
          <div className="mt-3 flex flex-wrap gap-3 text-xs">
            <button type="button" onClick={() => void downloadSetupFile()} className="text-accent hover:underline">
              Download it again
            </button>
            <button type="button" onClick={() => setCode({ ...code, mode: "manual" })} className="text-white/55 hover:text-white">
              Set it up by hand instead
            </button>
            <button type="button" onClick={() => setCode(null)} className="text-white/55 hover:text-white">
              Cancel
            </button>
          </div>
        </div>
      ) : code ? (
        <div className="mt-4 rounded-lg border border-white/[0.08] bg-white/[0.02] p-4">
          <p className="text-sm text-white/80">
            Your code: <span className="font-mono text-lg tracking-widest text-accent">{code.code}</span>{" "}
            <span className="text-xs text-white/40">(works once, for 10 minutes)</span>
          </p>
          <p className="mt-3 text-xs text-white/55">1. On the computer, in the Lumisk folder, run:</p>
          <Command text={`node companion/lumisk-link.mjs setup ${code.code} --server ${origin}`} />
          <p className="mt-3 text-xs text-white/55">
            That pairs it, starts Lumisk Link in the background and starts it at every sign-in (Windows). On macOS or Linux,
            then run <code className="font-mono">node companion/lumisk-link.mjs</code> and keep it open.
          </p>
          <p className="mt-3 text-xs text-white/55">Optional: allow another folder:</p>
          <Command text={`node companion/lumisk-link.mjs allow "D:\\Projects"`} />
          <p className="mt-3 text-xs text-white/40">
            By default it may use your Desktop, Documents and Downloads folders. Every action is logged on the computer in
            ~/.lumisk-link/activity.log. Waiting for it to connect…
          </p>
          <button type="button" onClick={() => setCode(null)} className="mt-2 text-xs text-white/55 hover:text-white">
            Cancel
          </button>
        </div>
      ) : (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          {(here.can || isWindows) && (
            <button
              type="button"
              onClick={() => void connectThisComputer()}
              disabled={busy === "code"}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-ink hover:opacity-90 disabled:opacity-50"
            >
              {busy === "code" ? "Preparing…" : "Connect this computer"}
            </button>
          )}
          <button
            type="button"
            onClick={() => void newCode()}
            disabled={busy === "code"}
            className="rounded-lg border border-white/15 px-4 py-2 text-sm text-white/85 hover:bg-white/[0.05] disabled:opacity-50"
          >
            {here.can || isWindows ? "Another computer" : "Connect a computer"}
          </button>
        </div>
      )}
    </Card>
  );
}

const FILE_KIND_LABEL: Record<string, string> = { image: "Image", document: "Document", data: "Data", text: "Text", folder: "Folder" };

function FilesCard() {
  const [data, setData] = useState<FilesResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api<FilesResponse>("/files")
      .then((res) => alive && setData(res))
      .catch((err) => alive && setError(errorMessage(err)));
    return () => {
      alive = false;
    };
  }, []);

  // A second click within a few seconds confirms the delete.
  useEffect(() => {
    if (!confirming) return;
    const timer = window.setTimeout(() => setConfirming(null), 4000);
    return () => window.clearTimeout(timer);
  }, [confirming]);

  async function remove(file: UploadedFile) {
    if (confirming !== file.id) {
      setConfirming(file.id);
      return;
    }
    setConfirming(null);
    setDeleting(file.id);
    try {
      await api(`/files/${file.id}`, { method: "DELETE" });
      setData((d) => (d ? { ...d, files: d.files.filter((f) => f.id !== file.id), used_bytes: Math.max(0, d.used_bytes - file.size) } : d));
      toast(`Deleted ${file.name}.`, "success");
    } catch (err) {
      toast(errorMessage(err, "Couldn't delete the file."), "error");
    } finally {
      setDeleting(null);
    }
  }

  const used = data ? Math.min(1, data.used_bytes / Math.max(1, data.storage_bytes)) : 0;
  return (
    <Card id="files" title="Files" description="Files and images you attached to chats. Deleting one removes it from every chat that used it.">
      {error && <p className="text-sm text-rose">{error}</p>}
      {!data && !error && <div className="skeleton h-24 rounded-xl" />}
      {data && (
        <>
          <div className="flex items-center justify-between text-xs text-white/50">
            <span>
              {formatBytes(data.used_bytes)} of {formatBytes(data.storage_bytes)} used
            </span>
            <span>Up to {formatBytes(data.limits.file_bytes)} per file</span>
          </div>
          <div
            className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-white/[0.06]"
            role="progressbar"
            aria-label="Storage used"
            aria-valuenow={Math.round(used * 100)}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div className={cn("h-full rounded-full", used > 0.9 ? "bg-rose" : "bg-brand text-ink-950")} style={{ width: `${Math.max(used * 100, data.used_bytes ? 1 : 0)}%` }} />
          </div>
          {data.files.length === 0 ? (
            <p className="mt-4 text-sm text-white/50">No files yet. Use the + button in a chat to attach images, documents, data or a folder.</p>
          ) : (
            <ul className="mt-4 divide-y divide-white/[0.05]">
              {data.files.map((f) => (
                <li key={f.id} className="flex items-center gap-3 py-2.5">
                  {f.kind === "image" ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={fileUrl(f.id)} alt="" loading="lazy" className="size-9 shrink-0 rounded-lg border border-white/10 object-cover" />
                  ) : (
                    <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-white/10 bg-white/[0.03] text-[10px] font-medium text-white/55 uppercase">
                      {f.kind === "folder" ? "dir" : (f.name.split(".").pop() ?? "").slice(0, 4)}
                    </span>
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm text-white/85">{f.name}</p>
                    <p className="text-xs text-white/40">
                      {FILE_KIND_LABEL[f.kind] ?? f.kind} · {formatBytes(f.size)} · {timeAgo(f.created_at)}
                      {typeof f.meta.note === "string" && <span className="text-amber/70"> · {f.meta.note}</span>}
                    </p>
                  </div>
                  <a href={fileUrl(f.id, true)} className="rounded-lg p-2 text-white/50 hover:bg-white/10 hover:text-white" aria-label={`Download ${f.name}`}>
                    <Download className="size-4" />
                  </a>
                  <button
                    onClick={() => void remove(f)}
                    disabled={deleting === f.id}
                    className={cn(
                      "rounded-lg px-2 py-1.5 text-xs transition disabled:opacity-50",
                      confirming === f.id ? "bg-rose/15 text-rose" : "text-white/50 hover:bg-white/10 hover:text-white",
                    )}
                    aria-label={confirming === f.id ? `Confirm deleting ${f.name}` : `Delete ${f.name}`}
                  >
                    {confirming === f.id ? "Delete?" : <Trash2 className="size-4" />}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}

function Header({ user }: { user: User }) {
  const router = useRouter();
  return (
    <div className="flex flex-wrap items-center gap-4">
      <Robot state="wave" size={56} />
      <div className="min-w-0 flex-1">
        <h1 className="font-display text-3xl font-semibold text-white">Settings</h1>
        <p className="mt-1 truncate text-sm text-white/55">
          {user.name ? `${user.name} · ` : ""}
          {user.email}
          {user.created_at ? ` · member since ${formatDate(user.created_at)}` : ""}
        </p>
      </div>
      <div className="flex items-center gap-2">
        {user.is_admin && (
          <Link href="/admin" className="flex items-center gap-1.5 rounded-lg border border-white/10 px-3.5 py-2 text-sm text-white/75 hover:text-white">
            <Shield className="size-4" /> Admin
          </Link>
        )}
        <button
          onClick={async () => {
            await logout();
            router.push("/");
          }}
          className="flex items-center gap-1.5 rounded-lg border border-white/10 px-3.5 py-2 text-sm text-white/75 hover:text-white"
        >
          <LogOut className="size-4" /> Log out
        </button>
      </div>
    </div>
  );
}

/** What the credits turned into, and whether the plan fits: from this person's own numbers. */
function LastThirtyDays({ plans, usage }: { plans: PlansResponse; usage: UsageSummary | null }) {
  if (!usage || usage.used === 0) return null;
  const made = madeList(usage);
  const fits = plans.plans.find((p) => p.id === usage.fits);
  return (
    <div className="mt-4 rounded-xl border border-white/[0.08] bg-ink-900/60 p-4">
      <h3 className="text-sm font-medium text-white/80">Your last {usage.days} days</h3>
      <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-sm text-white/60">
        {made.map((m) => (
          <li key={m.label}>
            <span className="text-lg font-medium text-white">{formatCredits(m.count)}</span> {m.label}
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-white/60">
        That took {formatCredits(usage.used)} credits.
        {usage.days_left !== null && usage.days_left < 60 &&
          (usage.days_left < 1
            ? " At this pace, what you have runs out today."
            : ` At this pace, what you have lasts about ${usage.days_left} more ${usage.days_left === 1 ? "day" : "days"}.`)}
        {fits && ` ${fits.name} is the smallest plan that covers a month like this.`}
      </p>
    </div>
  );
}

function PlanCard({ user }: { user: User }) {
  const router = useRouter();
  const plans = usePlans();
  const currency = useCurrency();
  const usage = useUsage(true);
  const [busy, setBusy] = useState<string | null>(null);
  const sub = user.subscription;
  const testSub = sub?.provider === "dev";
  const share = user.allowance > 0 ? Math.min(1, user.credits / user.allowance) : 0;
  const canPay = plans.stripe_enabled || plans.test_mode;
  // With real Stripe, plan changes for an existing subscriber happen in the billing portal.
  const changeInPortal = plans.stripe_enabled && !!sub && !testSub;

  async function run(key: string, task: () => Promise<unknown>) {
    setBusy(key);
    try {
      await task();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setBusy(null);
    }
  }

  // In rupees, the UPI page offers UPI and cards.
  const buy = async (body: CheckoutBody) => (currency === "inr" && plans.upi ? router.push(payHref(body)) : startCheckout(body));

  return (
    <Card id="billing" title="Plan & credits" description="One balance for every model and mode.">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="rounded-xl border border-white/[0.08] bg-ink-900/60 p-4">
          <p className="text-xs uppercase tracking-wider text-white/40">Current plan</p>
          <p className="mt-1 font-display text-2xl font-semibold text-white">{user.plan_name}</p>
          {sub ? (
            <p className="mt-1 text-sm text-white/55">
              {sub.interval === "year" ? "Yearly" : "Monthly"} · {sub.status}
              {sub.current_period_end && (
                <> · {sub.cancel_at_period_end ? "ends" : "renews"} {formatDate(sub.current_period_end)}</>
              )}
            </p>
          ) : (
            <p className="mt-1 text-sm text-white/55">
              {user.plan_id === "free" ? "Free forever · 10 credits every day you visit" : "Managed by an administrator"}
            </p>
          )}
          {testSub && <p className="mt-2 text-xs text-amber/90">Test mode: activated without payment (local development).</p>}
          <div className="mt-4 flex flex-wrap gap-2">
            {changeInPortal && (
              <button
                disabled={busy !== null}
                onClick={() => run("portal", openPortal)}
                className="rounded-lg border border-white/15 px-4 py-2 text-sm text-white/85 hover:text-white disabled:opacity-50"
              >
                {busy === "portal" ? "Opening…" : "Manage billing"}
              </button>
            )}
            {testSub && (
              <button
                disabled={busy !== null}
                onClick={() =>
                  run("cancel", async () => {
                    await api("/billing/cancel", { method: "POST" });
                    await refreshSession();
                    toast("Plan cancelled. You're back on Free; your credits stay.", "success");
                  })
                }
                className="rounded-lg border border-white/15 px-4 py-2 text-sm text-white/85 hover:text-white disabled:opacity-50"
              >
                {busy === "cancel" ? "Cancelling…" : "Cancel plan"}
              </button>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-white/[0.08] bg-ink-900/60 p-4">
          <p className="text-xs uppercase tracking-wider text-white/40">Credits</p>
          <p className="mt-1 font-display text-2xl font-semibold text-white">
            {formatCredits(user.credits)}
            <span className="ml-1 text-base font-normal text-white/40">/ {formatCredits(user.allowance)}</span>
          </p>
          <div className="mt-3 h-2 overflow-hidden rounded-full bg-white/[0.06]" role="meter" aria-valuemin={0} aria-valuemax={user.allowance} aria-valuenow={user.credits} aria-label="Credits left">
            <div className={cn("h-full rounded-full", share < 0.2 ? "bg-amber" : "bg-brand text-ink-950")} style={{ width: `${Math.max(2, share * 100)}%` }} />
          </div>
          <p className="mt-2 text-sm text-white/50">
            {share < 0.2 ? "Running low. A credit pack tops you up instantly." : "Failed requests are always refunded."}
          </p>
        </div>
      </div>

      <LastThirtyDays plans={plans} usage={usage} />

      {!canPay && <p className="mt-5 text-sm text-white/50">Payments aren&apos;t set up yet. Upgrades will be available soon.</p>}

      {canPay && !changeInPortal && (
        <div className="mt-6">
          <h3 className="text-sm font-medium text-white/80">
            {user.plan_id === "free" ? "Upgrade" : "Change plan"}
            {plans.test_mode && <span className="ml-2 text-xs font-normal text-amber/90">test mode · no payment is taken</span>}
          </h3>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            {plans.plans
              .filter((p) => p.id !== "free" && p.id !== user.plan_id)
              .map((p) => (
                <button
                  key={p.id}
                  disabled={busy !== null}
                  onClick={() => run(`plan:${p.id}`, () => buy({ plan_id: p.id, interval: "month", seats: 1 }))}
                  className={cn(
                    "rounded-xl border p-4 text-left transition hover:border-accent/40 disabled:opacity-50",
                    (usage?.fits ? p.id === usage.fits : p.popular) ? "border-accent/40 bg-accent/[0.06]" : "border-white/[0.08] bg-white/[0.02]",
                  )}
                >
                  <span className="flex items-center justify-between">
                    <span className="font-medium text-white">{p.name}</span>
                    <span className="text-sm text-white/60">
                      {formatPrice(planPrice(p, currency), currency)}
                      {p.per_seat ? "/seat" : ""}/mo
                    </span>
                  </span>
                  <span className="mt-1 block text-xs text-white/50">{formatCredits(p.monthly_credits)} credits a month</span>
                  <span className="mt-3 block text-sm text-accent">{busy === `plan:${p.id}` ? "Starting…" : `Switch to ${p.name} →`}</span>
                </button>
              ))}
          </div>
        </div>
      )}

      {canPay && (
        <div className="mt-6">
          <h3 className="text-sm font-medium text-white/80">Credit packs</h3>
          <div className="mt-3 flex flex-wrap gap-2">
            {plans.topups.map((t) => (
              <button
                key={t.id}
                disabled={busy !== null}
                onClick={() => run(`topup:${t.id}`, () => buy({ topup_id: t.id }))}
                className="rounded-lg border border-white/10 px-4 py-2 text-sm text-white/80 hover:border-accent/40 hover:text-white disabled:opacity-50"
              >
                {busy === `topup:${t.id}` ? "Starting…" : `${t.label} · ${formatPrice(packPrice(t, currency), currency)}`}
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-white/40">
            <button onClick={() => setCurrency(currency === "inr" ? "usd" : "inr")} className="underline hover:text-white/70">
              Show prices in {currency === "inr" ? "dollars" : "rupees"}
            </button>
            {" · "}Packs never expire while your account is active. <Link href="/legal/refunds" className="underline hover:text-white/70">Refund policy</Link>
          </p>
        </div>
      )}
    </Card>
  );
}

interface LedgerEntry {
  delta: number;
  balance_after: number;
  kind: string;
  note: string | null;
  task_id: string | null;
  created_at: string;
}

const KIND_LABEL: Record<string, string> = {
  signup: "Welcome credits",
  daily: "Daily bonus",
  referral: "Referral bonus",
  subscription: "Plan credits",
  topup: "Credit pack",
  admin_grant: "Adjustment",
  admin_debit: "Adjustment",
};

interface LedgerRow {
  key: string;
  label: string;
  note: string | null;
  delta: number;
  balance: number;
  at: string;
}

/** Hold, settle and refund rows of the same request become one line. */
function groupLedger(entries: LedgerEntry[]): LedgerRow[] {
  const rows: LedgerRow[] = [];
  const byTask = new Map<string, { row: LedgerRow; kinds: Set<string> }>();
  entries.forEach((entry, index) => {
    if (entry.task_id) {
      const group = byTask.get(entry.task_id);
      if (group) {
        group.row.delta += entry.delta;
        group.kinds.add(entry.kind);
        return;
      }
      const row: LedgerRow = { key: entry.task_id, label: "", note: null, delta: entry.delta, balance: entry.balance_after, at: entry.created_at };
      byTask.set(entry.task_id, { row, kinds: new Set([entry.kind]) });
      rows.push(row);
      return;
    }
    rows.push({
      key: `${entry.created_at}-${index}`,
      label: KIND_LABEL[entry.kind] ?? entry.kind.replace(/_/g, " "),
      note: entry.note,
      delta: entry.delta,
      balance: entry.balance_after,
      at: entry.created_at,
    });
  });
  for (const { row, kinds } of byTask.values()) {
    row.label = kinds.has("refund") ? "Request failed · refunded" : kinds.size === 1 && kinds.has("reserve") ? "Request in progress (on hold)" : "Request";
  }
  return rows;
}

function LedgerCard({ balance }: { balance: number }) {
  const [entries, setEntries] = useState<LedgerEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api<{ entries: LedgerEntry[] }>("/billing/ledger")
      .then((res) => alive && setEntries(res.entries))
      .catch((err) => alive && setError(errorMessage(err)));
    return () => {
      alive = false;
    };
    // Reload when the balance changes (a top-up or a finished request).
  }, [balance]);

  const rows = useMemo(() => (entries ? groupLedger(entries).slice(0, 30) : []), [entries]);

  return (
    <Card title="Credit history" description="Every grant and charge, newest first.">
      {error && <p className="text-sm text-rose">{error}</p>}
      {!entries && !error && <div className="skeleton h-24 rounded-xl" />}
      {entries && rows.length === 0 && <p className="text-sm text-white/50">No activity yet.</p>}
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[480px] text-left text-sm">
            <thead className="text-xs uppercase tracking-wider text-white/40">
              <tr>
                <th className="pb-2 font-medium">When</th>
                <th className="pb-2 font-medium">What</th>
                <th className="pb-2 text-right font-medium">Credits</th>
                <th className="pb-2 text-right font-medium">Balance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.05]">
              {rows.map((r) => (
                <tr key={r.key}>
                  <td className="py-2.5 pr-3 whitespace-nowrap text-white/45">{timeAgo(r.at)}</td>
                  <td className="py-2.5 pr-3 text-white/75">
                    {r.label}
                    {r.note && <span className="ml-2 text-white/40">{r.note}</span>}
                  </td>
                  <td className={cn("py-2.5 text-right font-mono", r.delta > 0 ? "text-mint" : r.delta < 0 ? "text-white/80" : "text-white/40")}>
                    {r.delta > 0 ? "+" : ""}
                    {formatCredits(r.delta)}
                  </td>
                  <td className="py-2.5 text-right font-mono text-white/45">{formatCredits(r.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function ReferralCard({ user }: { user: User }) {
  const plans = usePlans();
  const [copied, setCopied] = useState(false);
  const link = user.referral_code ? `${window.location.origin}/signup?ref=${user.referral_code}` : null;
  return (
    <Card title="Invite friends" description={`When a friend signs up with your link, you both get ${plans.referral_credits} credits.`}>
      {link ? (
        <div className="flex flex-col gap-2 sm:flex-row">
          <input readOnly value={link} aria-label="Your referral link" className="min-w-0 flex-1 rounded-xl border border-white/10 bg-ink-900/70 px-3 py-2.5 font-mono text-sm text-white/80" onFocus={(e) => e.currentTarget.select()} />
          <button
            onClick={async () => {
              if (await copyText(link)) {
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1600);
              }
            }}
            className="bg-brand flex items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-sm font-medium text-ink-950"
          >
            {copied ? <Check className="size-4" /> : <Copy className="size-4" />} {copied ? "Copied" : "Copy link"}
          </button>
        </div>
      ) : (
        <p className="text-sm text-white/50">Your referral link isn&apos;t ready yet.</p>
      )}
      <div className="mt-4 flex flex-wrap gap-4 text-sm text-white/55">
        <span className="flex items-center gap-1.5">
          <Flame className="size-4 text-amber" /> {user.streak_days}-day streak
        </span>
        <span className="flex items-center gap-1.5">
          <Gift className="size-4 text-accent" /> Referrals from the same network don&apos;t count
        </span>
      </div>
    </Card>
  );
}

const INSTRUCTIONS_MAX = 1_500;
const INSTRUCTION_EXAMPLES = ["Reply in Hindi unless I write in English.", "I'm a beginner: explain simply.", "Keep answers short."];

function InstructionsCard({ user }: { user: User }) {
  const saved = user.instructions ?? "";
  const [draft, setDraft] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const changed = draft.trim() !== saved;

  useEffect(() => setDraft(saved), [saved]);

  async function save(next: string) {
    setSaving(true);
    setError(null);
    try {
      const res = await api<{ user: User }>("/auth/prefs", { method: "PUT", json: { instructions: next.trim() } });
      sessionStore.set({ user: res.user, loaded: true });
      toast(next.trim() ? "Saved. New answers follow these instructions." : "Instructions cleared.", "success");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card
      id="instructions"
      title="Custom instructions"
      description="Tell every model how you'd like answers: your language, your level, the tone. They apply to every new answer."
    >
      <label htmlFor="instructions" className="text-sm text-white/70">
        What should every answer keep in mind?
      </label>
      <textarea
        id="instructions"
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value.slice(0, INSTRUCTIONS_MAX));
          setError(null);
        }}
        rows={4}
        maxLength={INSTRUCTIONS_MAX}
        aria-describedby="instructions-help"
        aria-invalid={Boolean(error)}
        className="mt-2 block w-full resize-y rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 text-sm leading-relaxed text-white placeholder:text-white/30 focus:border-accent/50 focus:outline-none"
        placeholder="For example: Reply in Hindi. I'm a student, so explain step by step."
      />
      <div id="instructions-help" className="mt-2 flex flex-wrap items-center gap-2 text-xs text-white/40">
        {!draft &&
          INSTRUCTION_EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => setDraft(example)}
              className="rounded-lg border border-white/10 px-2.5 py-1 text-white/60 hover:border-white/25 hover:text-white"
            >
              {example}
            </button>
          ))}
        <span className="ml-auto tabular-nums">
          {draft.length.toLocaleString()} / {INSTRUCTIONS_MAX.toLocaleString()}
        </span>
      </div>
      {error && (
        <p className="mt-2 text-sm text-rose" role="alert">
          {error}
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          disabled={!changed || saving}
          onClick={() => void save(draft)}
          className="bg-brand rounded-lg px-4 py-2 text-sm font-medium text-ink-950 disabled:opacity-40"
        >
          {saving ? "Saving…" : "Save instructions"}
        </button>
        {saved && (
          <button
            type="button"
            disabled={saving}
            onClick={() => {
              setDraft("");
              void save("");
            }}
            className="rounded-lg border border-white/15 px-4 py-2 text-sm text-white/75 hover:text-white disabled:opacity-40"
          >
            Clear instructions
          </button>
        )}
      </div>
    </Card>
  );
}

function PreferencesCard() {
  const { user } = useSession();
  const [sounds, setSounds] = useState(() => soundsEnabled());
  const [savingTeam, setSavingTeam] = useState(false);

  async function toggleAutoTeam() {
    if (!user || savingTeam) return;
    setSavingTeam(true);
    try {
      const res = await api<{ user: User }>("/auth/prefs", { method: "PUT", json: { auto_team: !user.auto_team } });
      sessionStore.set({ user: res.user, loaded: true });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSavingTeam(false);
    }
  }

  return (
    <Card title="Preferences">
      {user?.auto_team_available && (
        <div className="mb-5 flex items-center justify-between gap-4">
          <div>
            <p className="text-white/85">Team up on hard questions</p>
            <p className="text-sm text-white/45">
              When a question looks hard, 2–3 models draft answers and the strongest merges them. Better answers, a few more credits.
            </p>
          </div>
          <button
            role="switch"
            aria-checked={Boolean(user.auto_team)}
            aria-label="Team up on hard questions"
            disabled={savingTeam}
            onClick={() => void toggleAutoTeam()}
            className={cn("relative h-7 w-12 shrink-0 rounded-full border transition disabled:opacity-60", user.auto_team ? "border-accent/50 bg-accent/30" : "border-white/15 bg-white/[0.06]")}
          >
            <span className={cn("absolute top-0.5 size-5.5 rounded-full bg-white transition-all", user.auto_team ? "left-[1.375rem]" : "left-0.5")} />
          </button>
        </div>
      )}
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="text-white/85">Robot sounds</p>
          <p className="text-sm text-white/45">Small chimes when an answer finishes or a model switches. Off by default.</p>
        </div>
        <button
          role="switch"
          aria-checked={sounds}
          aria-label="Robot sounds"
          onClick={() => {
            const next = !sounds;
            setSoundsEnabled(next);
            setSounds(next);
            if (next) chime("done");
          }}
          className={cn("relative h-7 w-12 shrink-0 rounded-full border transition", sounds ? "border-accent/50 bg-accent/30" : "border-white/15 bg-white/[0.06]")}
        >
          <span className={cn("absolute top-0.5 size-5.5 rounded-full bg-white transition-all", sounds ? "left-[1.375rem]" : "left-0.5")} />
        </button>
      </div>
      <p className="mt-4 text-sm text-white/45">Animations follow your system&apos;s &ldquo;reduce motion&rdquo; setting.</p>
    </Card>
  );
}

function DataCard() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const { user } = useSession();
  const byLink = user?.has_password === false; // they sign in with Google or an emailed link
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);

  async function deleteAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!confirmed || !password) return;
    setBusy(true);
    try {
      await api("/auth/delete-account", { json: byLink ? { email: password } : { password } });
      sessionStore.set({ user: null, loaded: true });
      toast("Your account and data were deleted.", "success");
      router.replace("/");
    } catch (err) {
      toast(errorMessage(err), "error");
      setBusy(false);
    }
  }

  return (
    <Card title="Your data" description="Download everything we store about you, or delete your account.">
      <div className="flex flex-wrap gap-2">
        <a href={`${ENGINE_BASE}/auth/export`} download className="flex items-center gap-1.5 rounded-lg border border-white/10 px-4 py-2 text-sm text-white/80 hover:text-white">
          <Download className="size-4" /> Export my data (JSON)
        </a>
        <button onClick={() => setOpen((v) => !v)} aria-expanded={open} className="flex items-center gap-1.5 rounded-lg border border-rose/30 px-4 py-2 text-sm text-rose hover:bg-rose/10">
          <Trash2 className="size-4" /> Delete account
        </button>
      </div>
      {open && (
        <form onSubmit={deleteAccount} className="mt-5 rounded-xl border border-rose/25 bg-rose/[0.05] p-4">
          <p className="text-sm text-white/75">
            This permanently deletes your account, every conversation, shared links and your remaining credits. It can&apos;t be undone.
            Active paid plans should be cancelled first.
          </p>
          <label className="mt-4 block text-sm text-white/60" htmlFor="delete-password">
            {byLink ? "Your email address, to confirm" : "Your password"}
          </label>
          <input
            id="delete-password"
            type={byLink ? "email" : "password"}
            autoComplete={byLink ? "off" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full max-w-sm rounded-xl border border-white/10 bg-ink-900/70 px-3 py-2.5 text-white outline-none focus:border-rose/50"
          />
          <label className="mt-3 flex items-start gap-2 text-sm text-white/65">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 accent-rose" />
            I understand my {BRAND} account and data will be deleted permanently.
          </label>
          <button
            type="submit"
            disabled={!confirmed || !password || busy}
            className="mt-4 rounded-lg bg-rose px-5 py-2 text-sm font-medium text-ink-950 disabled:opacity-40"
          >
            {busy ? "Deleting…" : "Delete my account"}
          </button>
        </form>
      )}
    </Card>
  );
}
