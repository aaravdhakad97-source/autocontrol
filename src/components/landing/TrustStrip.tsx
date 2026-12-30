"use client";
import { Activity, Cpu, Plug } from "lucide-react";
import { formatCredits } from "@/lib/format";
import { useEngineStats, useModelsInfo } from "./useEngineInfo";

// Shown as plain text to indicate compatibility (no logos). Names are trademarks of their owners.
const COMPATIBLE = [
  "OpenAI",
  "Anthropic",
  "Google Gemini",
  "Mistral",
  "Groq",
  "DeepSeek",
  "xAI",
  "Perplexity",
  "OpenRouter",
  "Together AI",
  "Fireworks AI",
  "Cerebras",
  "Ollama (local)",
];

export function TrustStrip() {
  const stats = useEngineStats();
  const info = useModelsInfo();
  const connected = new Set(info?.catalog.filter((c) => c.connected).map((c) => c.name) ?? []);
  const named = new Set(COMPATIBLE);
  const more = info ? info.catalog.filter((c) => !named.has(c.name)).length : 0;

  const tiles = [
    stats && stats.models_connected > 0 && { icon: Cpu, value: formatCredits(stats.models_connected), label: "models connected right now" },
    stats && stats.providers_connected > 0 && { icon: Plug, value: formatCredits(stats.providers_connected), label: "providers online" },
    stats && stats.tasks_total > 0 && { icon: Activity, value: formatCredits(stats.tasks_total), label: "tasks completed" },
  ].filter(Boolean) as { icon: typeof Cpu; value: string; label: string }[];

  return (
    <section className="border-y border-white/[0.07] py-10" aria-label="Compatible providers and live engine stats">
      <div className="mx-auto max-w-6xl px-5">
        <p className="text-sm text-white/50">Works with your own API keys from</p>
        <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-2">
          {COMPATIBLE.map((name) => (
            <li key={name} className="flex items-center gap-2 text-base text-white/70">
              {connected.has(name) && <span className="size-1.5 rounded-full bg-mint" title="Connected on this server" />}
              {name}
            </li>
          ))}
          <li className="text-base text-white/40">{more > 0 ? `and ${more} more, plus any OpenAI-compatible server` : "plus any OpenAI-compatible server"}</li>
        </ul>
      </div>
      {tiles.length > 0 && (
        <div className="mx-auto mt-8 flex max-w-6xl flex-wrap gap-x-10 gap-y-4 px-5">
          {tiles.map((t) => (
            <div key={t.label} className="flex items-center gap-2.5">
              <t.icon className="size-4 text-accent" />
              <span className="font-mono text-lg font-medium text-white">{t.value}</span>
              <span className="text-sm text-white/45">{t.label}</span>
            </div>
          ))}
        </div>
      )}
      {stats?.mock_mode && (
        <p className="mx-auto mt-5 max-w-6xl px-5 text-sm text-amber/90">
          Demo mode: no API keys are connected yet, so answers come from built-in simulators. Add a provider key and real models take over automatically.
        </p>
      )}
    </section>
  );
}
