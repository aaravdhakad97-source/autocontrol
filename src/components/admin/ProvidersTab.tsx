"use client";
import { ExternalLink, KeyRound, Search, Stethoscope, Trash2, Unplug } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn, formatMs, pct } from "@/lib/format";
import { toast } from "@/lib/toast";
import type { CatalogEntry, ProvidersResponse, ProviderView } from "./types";
import { adminAction, agoUnix, Badge, Btn, ErrorNote, inputClass, Panel, RefreshButton, StatusPill, Toggle, useAdminResource } from "./ui";

export function ProvidersTab() {
  const { data, setData, error, loading, reload } = useAdminResource<ProvidersResponse>("/admin/providers", 15_000);

  function replace(view: ProviderView | null | undefined) {
    if (!view) return void reload();
    setData((d) => (d ? { ...d, providers: d.providers.map((p) => (p.id === view.id ? view : p)) } : d));
  }

  if (!data) return error ? <ErrorNote message={error} /> : <div className="skeleton h-64 rounded-xl" aria-busy="true" />;
  const notConnected = data.catalog.filter((c) => !c.connected);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-semibold text-white">Providers</h1>
        <span className="text-sm text-white/45">
          {data.providers.length} connected · keys are encrypted at rest and only ever shown masked
        </span>
        <span className="ml-auto" />
        <RefreshButton loading={loading} onClick={() => void reload()} />
      </div>
      <ErrorNote message={error} />
      {data.mock_mode && (
        <p className="rounded-xl border border-amber/30 bg-amber/[0.07] px-4 py-3 text-sm text-amber">
          No real provider is connected, so the engine runs on simulators. Add a key below or paste it into <code className="font-mono">.env</code>{" "}
          (picked up within ~10 seconds). Simulators switch off automatically once a real model is available.
        </p>
      )}

      <div className="grid gap-4 xl:grid-cols-2">
        {data.providers.map((p) => (
          <ProviderCard key={p.id} p={p} onChange={replace} onReload={() => void reload()} />
        ))}
      </div>

      {notConnected.length > 0 && (
        <Panel title="Connect a provider" description="Paste an API key. It's tested once, encrypted, and the provider's models are discovered automatically.">
          <div className="grid gap-3 md:grid-cols-2">
            {notConnected.map((c) => (
              <CatalogCard key={c.id} entry={c} onAdded={() => void reload()} />
            ))}
          </div>
          <p className="mt-4 text-xs text-white/40">
            Before launch, check each provider&apos;s terms of service about reselling or aggregating access.
          </p>
        </Panel>
      )}

      <CustomProviderForm onAdded={() => void reload()} />
    </div>
  );
}

function ProviderCard({ p, onChange, onReload }: { p: ProviderView; onChange: (view: ProviderView | null | undefined) => void; onReload: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null); // key id awaiting confirmation
  const [removingProvider, setRemovingProvider] = useState(false);
  const h = p.health;
  // Custom servers on this machine can still need a key (vLLM --api-key, a LiteLLM proxy...).
  const keyed = !p.is_mock && (p.custom || !p.is_local);

  async function run<T>(key: string, task: () => Promise<T>, success?: string) {
    setBusy(key);
    const result = await adminAction(task, success);
    setBusy(null);
    return result;
  }

  return (
    <Panel className={cn(h.killed && "border-rose/30")}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold text-white">{p.name}</h3>
        <StatusPill status={h.status} />
        {p.is_mock && <Badge tone="amber">simulator</Badge>}
        {p.is_local && <Badge tone="cyan">local</Badge>}
        {p.custom ? <Badge tone="violet">custom</Badge> : p.aggregator && <Badge tone="violet">aggregator</Badge>}
        {h.killed && <Badge tone="rose">kill switch on</Badge>}
        <label className="ml-auto flex items-center gap-2 text-xs text-white/55">
          Kill switch
          <Toggle
            label={`Kill switch for ${p.name}`}
            checked={h.killed}
            disabled={busy !== null}
            onChange={(killed) =>
              void run("kill", () => api(`/admin/providers/${p.id}/kill`, { json: { killed } }), killed ? `${p.name} disabled` : `${p.name} enabled`).then(onReload)
            }
          />
        </label>
      </div>
      {p.custom && p.base_url && <p className="mt-1 break-all font-mono text-xs text-white/40">{p.base_url}</p>}

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
        <Stat label="Success" value={h.requests ? pct(h.success_rate) : "–"} />
        <Stat label="Latency" value={h.latency_ms ? formatMs(h.latency_ms) : "–"} />
        <Stat label="Requests" value={`${h.requests}${h.failures ? ` · ${h.failures} failed` : ""}`} />
        <Stat label="Models" value={`${p.models_available} / ${p.models}`} />
        <Stat label="Last success" value={agoUnix(h.last_ok_at)} />
        <Stat label="Circuit" value={h.state === "open" ? `open · ${h.cooldown_s}s` : h.state.replace("_", "-")} />
      </dl>

      {h.last_error && (
        <p className="mt-3 break-words rounded-lg bg-rose/[0.06] px-3 py-2 font-mono text-xs text-rose/90">
          {h.last_error} <span className="text-white/35">· {agoUnix(h.last_error_at)}</span>
        </p>
      )}
      {p.discovery && (
        <p className="mt-2 text-xs text-white/45">
          {p.discovery.ok
            ? `Model discovery ${agoUnix(p.discovery.at)}: ${p.discovery.listed ?? 0} listed, ${p.discovery.added ?? 0} added${p.discovery.hidden?.length ? `, hidden (not offered by this key): ${p.discovery.hidden.join(", ")}` : ""}`
            : `Model discovery failed ${agoUnix(p.discovery.at)}: ${p.discovery.error}`}
        </p>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        <Btn
          disabled={busy !== null}
          onClick={() =>
            void run("check", () => api<{ ok: boolean; message: string; provider: ProviderView }>(`/admin/providers/${p.id}/check`, { method: "POST" })).then((res) => {
              if (!res) return;
              toast(res.ok ? `${p.name}: healthy` : `${p.name}: ${res.message}`, res.ok ? "success" : "error");
              onChange(res.provider);
            })
          }
        >
          <Stethoscope className="size-4" /> {busy === "check" ? "Checking…" : "Health check"}
        </Btn>
        {!p.is_mock && (
          <Btn
            disabled={busy !== null}
            onClick={() =>
              void run("discover", () => api<{ provider: ProviderView }>(`/admin/providers/${p.id}/discover`, { method: "POST" }), "Model list refreshed").then((res) =>
                res ? onChange(res.provider) : undefined,
              )
            }
          >
            <Search className="size-4" /> {busy === "discover" ? "Discovering…" : "Discover models"}
          </Btn>
        )}
        {p.custom &&
          (removingProvider ? (
            <span className="flex flex-wrap items-center gap-2" role="group" aria-label={`Remove ${p.name}?`}>
              <span className="text-xs text-white/55">Remove {p.name}? Its keys and models go with it.</span>
              <Btn
                tone="danger"
                disabled={busy !== null}
                onClick={() => {
                  setRemovingProvider(false);
                  void run("remove-provider", () => api(`/admin/custom-providers/${p.id}`, { method: "DELETE" }), `${p.name} removed`).then(onReload);
                }}
              >
                Remove
              </Btn>
              <Btn onClick={() => setRemovingProvider(false)}>Cancel</Btn>
            </span>
          ) : (
            <Btn disabled={busy !== null} onClick={() => setRemovingProvider(true)}>
              <Unplug className="size-4" /> Remove provider
            </Btn>
          ))}
      </div>

      {p.simulator && <SimulatorControls p={p} onChange={onChange} />}

      {keyed && (
        <div className="mt-5 border-t border-white/[0.06] pt-4">
          <h4 className="text-sm font-medium text-white/80">API keys</h4>
          <ul className="mt-2 space-y-2">
            {p.keys.map((k) => (
              <li key={k.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-white/[0.06] px-3 py-2 text-sm">
                <KeyRound className="size-4 text-white/35" />
                <span className="font-mono text-white/80">{k.masked}</span>
                <span className="text-white/45">{k.label}</span>
                <Badge tone={k.source === "env" ? "plain" : "cyan"}>{k.source === "env" ? ".env" : "dashboard"}</Badge>
                <Badge tone={k.status === "active" ? "plain" : "amber"}>
                  {k.status}
                  {k.cooldown_s > 0 ? ` · ${k.cooldown_s}s` : ""}
                </Badge>
                {k.failures > 0 && <span className="text-xs text-white/40">{k.failures} failures</span>}
                {k.last_error && <span className="w-full text-xs text-rose/80">{k.last_error}</span>}
                {!k.id.startsWith("env-") &&
                  (removing === k.id ? (
                    // confirmed inline: window.confirm() is blocked in some embedded browsers
                    <span className="ml-auto flex items-center gap-2" role="group" aria-label={`Remove key ${k.masked}?`}>
                      <span className="text-xs text-white/55">
                        {p.keys.length > 1 ? "Remove? Requests use the other keys." : "Remove? This is the last key."}
                      </span>
                      <Btn
                        tone="danger"
                        disabled={busy !== null}
                        onClick={() => {
                          setRemoving(null);
                          void run("remove", () => api(`/admin/keys/${k.id}`, { method: "DELETE" }), "Key removed").then(onReload);
                        }}
                      >
                        Remove
                      </Btn>
                      <Btn onClick={() => setRemoving(null)}>Cancel</Btn>
                    </span>
                  ) : (
                    <button
                      className="ml-auto rounded-full p-1.5 text-white/40 hover:bg-rose/10 hover:text-rose"
                      aria-label={`Remove key ${k.masked}`}
                      disabled={busy !== null}
                      onClick={() => setRemoving(k.id)}
                    >
                      <Trash2 className="size-4" />
                    </button>
                  ))}
              </li>
            ))}
            {p.keys.length === 0 && (
              <li className="text-sm text-white/45">
                {p.custom ? "No key: requests are sent without one, which suits servers without sign-in (LM Studio, vLLM)." : "No keys."}
              </li>
            )}
          </ul>
          <AddKeyForm providerId={p.id} providerName={p.name} onAdded={(view) => (view ? onChange(view) : onReload())} />
        </div>
      )}
    </Panel>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-white/40">{label}</dt>
      <dd className="text-white/85 tabular-nums">{value}</dd>
    </div>
  );
}

function SimulatorControls({ p, onChange }: { p: ProviderView; onChange: (view: ProviderView) => void }) {
  const sim = p.simulator!;
  const [rate, setRate] = useState(Math.round(sim.failure_rate * 100));
  const timer = useRef<number | undefined>(undefined);
  const dirty = useRef(false);

  // Follow server updates unless the slider is being dragged.
  useEffect(() => {
    if (!dirty.current) setRate(Math.round(sim.failure_rate * 100));
  }, [sim.failure_rate]);

  function save(body: { outage?: boolean; failure_rate?: number; reject_key?: boolean }) {
    void adminAction(() => api<{ provider: ProviderView }>("/admin/simulator", { json: { provider_id: p.id, ...body } })).then((res) => {
      dirty.current = false;
      if (res) onChange(res.provider);
    });
  }

  return (
    <div className="mt-5 rounded-xl border border-amber/20 bg-amber/[0.04] p-3">
      <p className="text-xs font-medium uppercase tracking-wider text-amber/80">Failover drill</p>
      <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-3 text-sm text-white/70">
        <label className="flex items-center gap-2">
          <Toggle label={`Simulate an outage of ${p.name}`} checked={sim.outage} onChange={(outage) => save({ outage })} />
          Simulate outage
        </label>
        <label className="flex items-center gap-2">
          <Toggle label={`Make ${p.name} reject its API key`} checked={sim.reject_key} onChange={(reject_key) => save({ reject_key })} />
          Reject key
        </label>
        <label className="flex flex-1 items-center gap-3">
          <span className="whitespace-nowrap">Failure rate</span>
          <input
            type="range"
            min={0}
            max={100}
            step={5}
            value={rate}
            aria-label={`Failure rate for ${p.name}`}
            className="min-w-24 flex-1 accent-accent"
            onChange={(e) => {
              const next = Number(e.target.value);
              dirty.current = true;
              setRate(next);
              window.clearTimeout(timer.current);
              timer.current = window.setTimeout(() => save({ failure_rate: next / 100 }), 400);
            }}
          />
          <span className="w-10 text-right tabular-nums">{rate}%</span>
        </label>
      </div>
      <p className="mt-2 text-xs text-white/40">
        Send a chat message while one of these is on: the answer should arrive from a backup model with no error shown.
      </p>
    </div>
  );
}

function AddKeyForm({ providerId, providerName, onAdded }: { providerId: string; providerName: string; onAdded: (view: ProviderView | null) => void }) {
  const [key, setKey] = useState("");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (key.trim().length < 8) return;
    setBusy(true);
    const res = await adminAction(() =>
      api<{ provider: ProviderView | null; check: { ok: boolean; message: string } }>(`/admin/providers/${providerId}/keys`, { json: { key: key.trim(), label: label.trim() } }),
    );
    setBusy(false);
    if (!res) return;
    setKey("");
    setLabel("");
    toast(res.check.ok ? `${providerName} key works. Models are being discovered.` : res.check.message, res.check.ok ? "success" : "error", 7000);
    onAdded(res.provider);
  }

  return (
    <form onSubmit={submit} className="mt-3 flex flex-wrap gap-2">
      <input
        type="password"
        autoComplete="off"
        spellCheck={false}
        value={key}
        onChange={(e) => setKey(e.target.value)}
        placeholder={`New ${providerName} API key`}
        aria-label={`New ${providerName} API key`}
        className={cn(inputClass, "min-w-0 flex-[2] font-mono")}
      />
      <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Label (optional)" aria-label="Key label" maxLength={80} className={cn(inputClass, "min-w-0 flex-1")} />
      <Btn type="submit" tone="primary" disabled={busy || key.trim().length < 8}>
        {busy ? "Testing…" : "Add & test"}
      </Btn>
    </form>
  );
}

function CustomProviderForm({ onAdded }: { onAdded: () => void }) {
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const [models, setModels] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = name.trim().length >= 2 && /^https?:\/\/\S+$/i.test(baseUrl.trim());

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    const res = await adminAction(() =>
      api<{ provider: ProviderView }>("/admin/custom-providers", {
        json: { name: name.trim(), base_url: baseUrl.trim(), key: key.trim(), models: models.split(/[\s,]+/).filter(Boolean) },
      }),
    );
    setBusy(false);
    if (!res) return;
    setName("");
    setBaseUrl("");
    setKey("");
    setModels("");
    const count = res.provider.models;
    toast(`${res.provider.name} is connected with ${count} model${count === 1 ? "" : "s"}.`, "success", 7000);
    onAdded();
  }

  return (
    <Panel
      title="Add an OpenAI-compatible server"
      description="Any API that uses the OpenAI chat format: a provider not listed above, or your own server (LM Studio, vLLM, llama.cpp, LiteLLM). It's tested before anything is saved."
    >
      <form onSubmit={submit} className="grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-sm text-white/70">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="My GPU server" maxLength={40} className={inputClass} />
        </label>
        <label className="grid gap-1 text-sm text-white/70">
          Base URL
          <input
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="https://api.example.com/v1"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            maxLength={300}
            className={cn(inputClass, "font-mono")}
          />
        </label>
        <label className="grid gap-1 text-sm text-white/70">
          <span>
            API key <span className="text-white/40">(optional)</span>
          </span>
          <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck={false} maxLength={500} className={cn(inputClass, "font-mono")} />
        </label>
        <label className="grid gap-1 text-sm text-white/70">
          <span>
            Model names <span className="text-white/40">(only if the server doesn&apos;t list them)</span>
          </span>
          <input value={models} onChange={(e) => setModels(e.target.value)} placeholder="model-a, model-b" spellCheck={false} className={cn(inputClass, "font-mono")} />
        </label>
        <div className="flex flex-wrap items-center gap-3 md:col-span-2">
          <Btn type="submit" tone="primary" disabled={busy || !ready}>
            {busy ? "Testing…" : "Test & add"}
          </Btn>
          <p className="min-w-0 flex-1 text-xs text-white/40">
            Use https:// for a server on another machine; http:// only works for this machine (localhost). Addresses on a private network are refused. The key is encrypted and never shown again.
          </p>
        </div>
      </form>
    </Panel>
  );
}

function CatalogCard({ entry, onAdded }: { entry: CatalogEntry; onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-white/[0.08] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-white">{entry.name}</span>
        {entry.aggregator && <Badge tone="violet">aggregator</Badge>}
        <a href={entry.website} target="_blank" rel="noopener noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs text-white/45 hover:text-white">
          Get a key <ExternalLink className="size-3" />
        </a>
      </div>
      <p className="mt-1 font-mono text-xs text-white/40">{entry.env.join(" · ")}</p>
      {open ? (
        <AddKeyForm providerId={entry.id} providerName={entry.name} onAdded={onAdded} />
      ) : (
        <button onClick={() => setOpen(true)} className="mt-2 text-sm text-accent hover:underline">
          Add key
        </button>
      )}
    </div>
  );
}
