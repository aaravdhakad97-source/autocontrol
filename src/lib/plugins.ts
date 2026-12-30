/** Plugins the user can switch on or off. They run inside the engine before the models answer. */
import { api } from "./api";

export interface PluginInfo {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  available: boolean;
  reason: string | null;
  coming_soon: boolean;
}

export interface PluginsResponse {
  plugins: PluginInfo[];
  editable: boolean;
  search_provider: string | null;
}

export const TOOL_LABEL: Record<string, string> = {
  web_search: "Web search",
  web_page: "Read links",
  calculator: "Calculator",
  clock: "Date & time",
  code_runner: "Code runner",
};

export function activeCount(data: PluginsResponse | null): number {
  return data ? data.plugins.filter((p) => p.enabled && p.available).length : 0;
}

export function loadPlugins(): Promise<PluginsResponse> {
  return api<PluginsResponse>("/plugins");
}

export function setPlugin(id: string, enabled: boolean): Promise<PluginsResponse> {
  return api<PluginsResponse>(`/plugins/${encodeURIComponent(id)}`, { method: "PUT", json: { enabled } });
}

/** Hostname without "www.", for compact source chips. */
export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** Only ever link to http(s) URLs. */
export function safeHref(url: string): string | undefined {
  return /^https?:\/\//i.test(url) ? url : undefined;
}
