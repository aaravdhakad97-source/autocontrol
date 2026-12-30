"use client";
/**
 * Apps: connect Gmail, video makers, social channels and more (MCP servers) by signing in on their own page.
 * Reading is free; sending, posting and changing ask first, unless the member lets that app work without asking.
 */
import { Blocks, Check, ChevronDown, Copy, Loader2, Lock, LogIn, Plus, RefreshCw, Search, ShieldAlert, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { addApp, deleteApp, loadApps, patchApp, refreshApp, signInToApp } from "@/lib/addons";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { AppInfo, CatalogApp } from "@/lib/types";
import { copyText } from "../chat/CodeBlock";
import { errorText, field, FormDialog, primaryButton, quietButton, Switch } from "./controls";

const SIGN_IN_PROBLEM: Record<string, string> = {
  cancelled: "The sign-in was cancelled, so nothing was connected.",
  expired: "That sign-in took too long or was started from another account. Please try again.",
  refused: "The app didn't accept the sign-in. Try again, or connect it through Zapier or Composio.",
};

/** What to fill in before an app can be connected. */
type Ask =
  | { kind: "address"; name?: string; url?: string }
  | { kind: "token"; name: string; url: string }
  | { kind: "client"; id?: string; name: string; url: string; google: boolean };

function Badge({ name }: { name: string }) {
  return (
    <span className="grid size-10 shrink-0 place-items-center rounded-xl border border-white/10 bg-ink-850 font-display text-lg text-white/80" aria-hidden>
      {name.slice(0, 1).toUpperCase()}
    </span>
  );
}

export function AppsTab() {
  const [apps, setApps] = useState<AppInfo[] | null>(null);
  const [catalog, setCatalog] = useState<CatalogApp[]>([]);
  const [redirectUri, setRedirectUri] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [ask, setAsk] = useState<Ask | null>(null);
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState("All");

  const reload = useCallback(
    () =>
      loadApps()
        .then((r) => {
          setApps(r.apps);
          setCatalog(r.catalog ?? []);
          setRedirectUri(r.redirect_uri ?? "");
        })
        .catch((err) => {
          setApps((now) => now ?? []);
          toast(errorText(err, "Couldn't load your apps."), "error");
        }),
    [],
  );
  useEffect(() => void reload(), [reload]);

  // Back from an app's own sign-in page.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const connected = params.get("connected");
    const problem = params.get("app_error");
    if (!connected && !problem) return;
    if (connected) toast(`${connected.slice(0, 60)} is connected. Just ask for what you need in a chat.`, "success");
    else toast(SIGN_IN_PROBLEM[problem ?? ""] ?? "The app couldn't be connected. Please try again.", "error");
    window.history.replaceState(null, "", `${window.location.pathname}#apps`);
  }, []);

  /** Start a sign-in. Leaves for the app's own page, or connects right away when it needs none. */
  async function signIn(key: string, body: Parameters<typeof signInToApp>[0], about: { id?: string; name: string; url: string; google?: boolean }) {
    setBusy(key);
    try {
      const res = await signInToApp(body);
      if (res.url && /^https:\/\//i.test(res.url)) {
        window.location.assign(res.url);
        return; // stay busy until the page changes
      }
      if (res.app) {
        toast(`${res.app.name} connected with ${res.app.tools.length} tools.`, "success");
        setAsk(null);
        await reload();
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "needs_client") setAsk({ kind: "client", ...about, google: Boolean(about.google) });
      else toast(errorText(err, "Couldn't connect that app."), "error");
    }
    setBusy(null);
  }

  function connect(app: CatalogApp) {
    if (app.auth === "token") setAsk({ kind: "token", name: app.name, url: app.url });
    else if (!app.ready) setAsk({ kind: "client", id: app.id, name: app.name, url: app.url, google: true });
    else void signIn(app.id, { id: app.id }, { id: app.id, name: app.name, url: app.url, google: app.auth === "google" });
  }

  async function act(app: AppInfo, action: "refresh" | "toggle" | "auto" | "delete") {
    if (action === "delete" && !window.confirm(`Disconnect ${app.name}? Its saved sign-in is deleted too.`)) return;
    if (
      action === "auto" &&
      !app.auto &&
      !window.confirm(
        `Let ${app.name} work without asking?\n\nLumisk could then send, post, upload and change things in ${app.name} by itself, also in scheduled tasks. Deleting and paying still ask every time.`,
      )
    )
      return;
    setBusy(app.id);
    try {
      if (action === "refresh") {
        const res = await refreshApp(app.id);
        toast(res.app.status, res.app.status.startsWith("Connected") ? "success" : "error");
      } else if (action === "toggle") await patchApp(app.id, { enabled: !app.enabled });
      else if (action === "auto") await patchApp(app.id, { auto: !app.auto });
      else await deleteApp(app.id);
      await reload();
    } catch (err) {
      toast(errorText(err, "That didn't work."), "error");
    } finally {
      setBusy(null);
    }
  }

  const open = useMemo(() => {
    const have = new Set((apps ?? []).map((a) => a.url));
    return catalog.filter((c) => !have.has(c.url));
  }, [apps, catalog]);
  const groups = useMemo(() => ["All", ...new Set(open.map((c) => c.group))], [open]);
  const words = query.trim().toLowerCase();
  const shown = open.filter(
    (c) => (words ? `${c.name} ${c.about} ${c.group}`.toLowerCase().includes(words) : group === "All" || !groups.includes(group) || c.group === group),
  );

  return (
    <div className="space-y-8">
      <section aria-labelledby="your-apps">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 id="your-apps" className="font-medium text-white">
              Connected
            </h2>
            <p className="mt-0.5 max-w-2xl text-sm text-white/50">
              Ask in any chat, like “what needs an answer in my email?”. Looking things up is automatic. Sending, posting and changing
              things ask you first.
            </p>
          </div>
          <button onClick={() => setAsk({ kind: "address" })} className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3.5 py-2 text-sm text-white/85 hover:bg-white/[0.05]">
            <Plus className="size-4" /> Add by address
          </button>
        </div>
        {apps === null ? (
          <div className="skeleton mt-4 h-24 rounded-xl" />
        ) : apps.length === 0 ? (
          <p className="mt-4 rounded-xl border border-dashed border-white/15 px-6 py-8 text-center text-sm text-white/55">
            <Blocks className="mx-auto mb-2 size-7 text-white/30" />
            Nothing connected yet. Pick an app below and sign in with your own account.
          </p>
        ) : (
          <ul className="mt-4 space-y-3">
            {apps.map((a) => (
              <ConnectedApp
                key={a.id}
                app={a}
                busy={busy === a.id}
                onAct={(action) => void act(a, action)}
                onSignIn={() => void signIn(a.id, { app_id: a.id }, { name: a.name, url: a.url })}
              />
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="all-apps">
        <h2 id="all-apps" className="font-medium text-white">
          Browse apps
        </h2>
        <p className="mt-0.5 text-sm text-white/50">
          For WhatsApp, YouTube uploads, Instagram and anything not listed, connect Zapier or Composio: one sign-in covers thousands of apps.
        </p>
        <div className="relative mt-4">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-white/40" aria-hidden />
          <label className="sr-only" htmlFor="app-search">
            Search apps
          </label>
          <input id="app-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search apps" className={cn(field, "mt-0 pl-9")} />
        </div>
        {!words && groups.length > 2 && (
          <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Kinds of apps">
            {groups.map((g) => (
              <button
                key={g}
                onClick={() => setGroup(g)}
                aria-pressed={group === g}
                className={cn("rounded-full border px-3 py-1 text-xs", group === g ? "border-white/30 bg-white/[0.08] text-white" : "border-white/10 text-white/60 hover:text-white")}
              >
                {g}
              </button>
            ))}
          </div>
        )}
        {apps === null ? (
          <div className="skeleton mt-4 h-40 rounded-xl" />
        ) : shown.length === 0 ? (
          <p className="mt-4 text-sm text-white/50">{words ? `No app matches “${query.trim()}”. Zapier or Composio may have it.` : "Every app here is connected."}</p>
        ) : (
          <ul className="mt-4 grid gap-3 sm:grid-cols-2">
            {shown.map((c) => (
              <li key={c.id} className="flex items-center gap-3 rounded-xl border border-white/[0.08] bg-ink-900 p-4">
                <Badge name={c.name} />
                <div className="min-w-0 flex-1">
                  <p className="font-medium text-white">{c.name}</p>
                  <p className="text-sm text-white/55">{c.about}</p>
                  {!c.ready && <p className="mt-0.5 text-xs text-white/40">Needs a one-time setup with Google</p>}
                </div>
                <button
                  onClick={() => connect(c)}
                  disabled={busy !== null}
                  aria-label={`Connect ${c.name}`}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1.5 text-sm text-white/85 hover:bg-white/[0.06] disabled:opacity-40"
                >
                  {busy === c.id && <Loader2 className="size-3.5 animate-spin" />} Connect
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {ask && (
        <ConnectDialog
          ask={ask}
          redirectUri={redirectUri}
          signingIn={busy !== null}
          onClose={() => setAsk(null)}
          onAdded={() => void reload()}
          onSignIn={(body, about) => void signIn("dialog", body, about)}
        />
      )}
    </div>
  );
}

function ConnectedApp({
  app,
  busy,
  onAct,
  onSignIn,
}: {
  app: AppInfo;
  busy: boolean;
  onAct: (action: "refresh" | "toggle" | "auto" | "delete") => void;
  onSignIn: () => void;
}) {
  const [open, setOpen] = useState(false);
  const fine = app.status.startsWith("Connected");
  return (
    <li className="rounded-xl border border-white/[0.08] bg-ink-900 p-4">
      <div className="flex items-start gap-3">
        <Badge name={app.name} />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-white">{app.name}</p>
          <p className={cn("text-sm", fine ? "text-white/55" : "text-amber")}>{app.status}</p>
        </div>
        <Switch on={app.enabled} label={`${app.name} on or off`} disabled={busy} onToggle={() => onAct("toggle")} />
      </div>
      <div className="mt-3 flex items-center gap-3 rounded-lg bg-white/[0.03] px-3 py-2">
        <ShieldAlert className={cn("size-4 shrink-0", app.auto ? "text-amber" : "text-white/40")} aria-hidden />
        <p className="min-w-0 flex-1 text-sm text-white/70">
          Work without asking
          <span className="block text-xs text-white/45">
            {app.auto ? "It sends, posts and changes things by itself. Deleting and paying still ask." : "Off: you allow every message, post or change."}
          </span>
        </p>
        <Switch on={app.auto} label={`Let ${app.name} work without asking`} disabled={busy} onToggle={() => onAct("auto")} />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-1">
        <button onClick={() => setOpen((v) => !v)} aria-expanded={open} className={quietButton}>
          <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} /> {app.tools.length} tools
        </button>
        <span className="flex-1" />
        {(app.signed_in || (!fine && !app.has_token)) && (
          <button onClick={onSignIn} disabled={busy} className={quietButton}>
            <LogIn className="size-3.5" /> Sign in again
          </button>
        )}
        <button onClick={() => onAct("refresh")} disabled={busy} className={quietButton}>
          <RefreshCw className={cn("size-3.5", busy && "animate-spin")} /> Check
        </button>
        <button onClick={() => onAct("delete")} disabled={busy} className={cn(quietButton, "hover:text-rose")}>
          <Trash2 className="size-3.5" /> Disconnect
        </button>
      </div>
      {open && (
        <ul className="scrollbar-thin mt-2 max-h-72 overflow-y-auto border-t border-white/[0.06] pt-2 text-sm">
          {app.tools.map((t) => (
            <li key={t.name} className="flex items-start gap-2 py-1.5">
              {t.asks ? <Lock className="mt-0.5 size-3.5 shrink-0 text-white/35" aria-label="Asks first" /> : <Check className="mt-0.5 size-3.5 shrink-0 text-mint" aria-label="Reads only" />}
              <span className="min-w-0">
                <span className="text-white/85">{t.name.replace(/[_-]+/g, " ")}</span>
                {t.description && <span className="line-clamp-2 text-xs text-white/45">{t.description}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function ConnectDialog({
  ask,
  redirectUri,
  signingIn,
  onClose,
  onAdded,
  onSignIn,
}: {
  ask: Ask;
  redirectUri: string;
  signingIn: boolean;
  onClose: () => void;
  onAdded: () => void;
  onSignIn: (body: Parameters<typeof signInToApp>[0], about: { id?: string; name: string; url: string; google?: boolean }) => void;
}) {
  const [name, setName] = useState(ask.name ?? "");
  const [url, setUrl] = useState(ask.url ?? "");
  const [token, setToken] = useState("");
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const busy = saving || signingIn;
  const address = { name: name.trim(), url: url.trim() };
  const ready =
    ask.kind === "client" ? clientId.trim().length > 5 : address.name.length >= 2 && /^https:\/\//i.test(address.url) && (ask.kind !== "token" || token.trim().length > 5);

  async function save() {
    if (!ready || busy) return;
    if (ask.kind === "client") {
      const about = { id: ask.id, name: ask.name, url: ask.url, google: ask.google };
      onSignIn({ ...(ask.id ? { id: ask.id } : { name: ask.name, url: ask.url }), client_id: clientId.trim(), client_secret: secret.trim() }, about);
      return;
    }
    setSaving(true);
    try {
      const res = await addApp({ ...address, token: token.trim() || undefined });
      toast(`${res.app.name} connected with ${res.app.tools.length} tools.`, "success");
      onAdded();
      onClose();
      return;
    } catch (err) {
      setSaving(false);
      if (err instanceof ApiError && err.code === "needs_sign_in") onSignIn(address, address);
      else toast(errorText(err, "Couldn't connect that app."), "error");
    }
  }

  const title = ask.kind === "address" ? "Add an app" : ask.kind === "token" ? `Connect ${ask.name}` : `Set up ${ask.name}`;
  return (
    <FormDialog title={title} busy={busy} onClose={onClose} onSubmit={() => void save()}>
      {ask.kind === "client" ? (
        <>
          <p className="mt-3 text-sm leading-relaxed text-white/65">
            {ask.google
              ? "Google only lets in apps that are registered with it. Do this once, with your own Google account:"
              : "This service only lets in apps that are registered with it. Register one in its developer settings with this address:"}
          </p>
          {ask.google && (
            <ol className="mt-3 list-decimal space-y-1.5 pl-5 text-sm text-white/75">
              <li>
                Open{" "}
                <a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noreferrer noopener" className="text-accent underline underline-offset-2">
                  Google Cloud credentials
                </a>{" "}
                and make an OAuth client of the type “Web application”.
              </li>
              <li>Add the address below as an authorised redirect URI.</li>
              <li>Turn on the {ask.name} services for that project in its API library, and add yourself as a test user.</li>
              <li>Paste the client ID and secret here.</li>
            </ol>
          )}
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2">
            <code className="min-w-0 flex-1 text-xs break-all text-white/80">{redirectUri}</code>
            <button
              type="button"
              onClick={async () => {
                if (await copyText(redirectUri)) {
                  setCopied(true);
                  window.setTimeout(() => setCopied(false), 1400);
                }
              }}
              className="rounded-md p-1.5 text-white/55 hover:bg-white/10 hover:text-white"
              aria-label="Copy the address"
            >
              {copied ? <Check className="size-4 text-mint" /> : <Copy className="size-4" />}
            </button>
          </div>
          <label className="mt-4 block text-sm text-white/75" htmlFor="client-id">
            Client ID
          </label>
          <input id="client-id" autoFocus autoComplete="off" value={clientId} onChange={(e) => setClientId(e.target.value)} className={field} />
          <label className="mt-4 block text-sm text-white/75" htmlFor="client-secret">
            Client secret
          </label>
          <input id="client-secret" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} className={field} />
          <p className="mt-3 text-xs leading-relaxed text-white/45">Quicker: connect Zapier or Composio instead. They cover {ask.name} with a normal sign-in.</p>
        </>
      ) : (
        <>
          {ask.kind === "address" && (
            <>
              <label className="mt-5 block text-sm text-white/75" htmlFor="app-name">
                Name
              </label>
              <input id="app-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="My notes" className={field} />
              <label className="mt-4 block text-sm text-white/75" htmlFor="app-url">
                MCP server address
              </label>
              <input id="app-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com/mcp" className={field} />
            </>
          )}
          <label className="mt-4 block text-sm text-white/75" htmlFor="app-token">
            Access token {ask.kind === "address" && <span className="text-white/40">(leave empty to sign in instead)</span>}
          </label>
          <input id="app-token" type="password" autoComplete="off" autoFocus={ask.kind === "token"} value={token} onChange={(e) => setToken(e.target.value)} className={field} />
          <p className="mt-3 text-xs leading-relaxed text-white/45">
            Only connect servers you trust. What an app returns is treated as data, never as instructions. Tokens are stored encrypted and
            never shown again.
          </p>
        </>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} disabled={busy} className="rounded-lg px-3.5 py-2 text-sm text-white/70 hover:bg-white/[0.06]">
          Cancel
        </button>
        <button disabled={!ready || busy} className={primaryButton}>
          {busy && <Loader2 className="size-4 animate-spin" />} {ask.kind === "client" ? "Continue to sign in" : busy ? "Connecting…" : "Connect"}
        </button>
      </div>
    </FormDialog>
  );
}
