/** Shapes returned by the engine's /admin API (engine/app/routes/admin.py). */
import type { Candidate, Classification } from "@/lib/types";

export interface Weights {
  quality: number;
  reliability: number;
  speed: number;
  cost: number;
}

export interface DailyPoint {
  date: string;
  tasks: number;
  credits: number;
  cost_usd: number;
}

export interface AdminBusiness {
  days: number;
  steps: { id: string; label: string; people: number }[];
  /** A month's income from running plans, in paise and cents. */
  income: { inr: number; usd: number };
  income_unknown: number;
  subscribers: number;
  started: number;
  ended: number;
  ending: number;
  late: number;
  plans: { id: string; name: string; members: number; active: number; requests: number; cost_usd: number; cost_per_person_usd: number | null; price_usd: number; credits: number }[];
  stripe_test: boolean;
  stripe_enabled: boolean;
}

export interface AdminOverview {
  users_total: number;
  guests_total: number;
  signups_24h: number;
  tasks_24h: number;
  tasks_done_24h: number;
  tasks_failed_24h: number;
  success_rate_24h: number | null;
  model_calls_24h: number;
  model_success_24h: number | null;
  spend_usd_24h: number;
  credits_charged_24h: number;
  credit_value_usd_24h: number;
  running_tasks: number;
  waiting_tasks: number;
  places: number;
  providers_connected: number;
  models_available: number;
  mock_mode: boolean;
  daily: DailyPoint[];
}

export interface ProviderKeyView {
  id: string;
  label: string;
  source: string;
  masked: string;
  status: string;
  cooldown_s: number;
  failures: number;
  last_error: string | null;
}

export type HealthStatus = "operational" | "degraded" | "down" | "disabled";

export interface ProviderHealth {
  state: string;
  status: HealthStatus;
  success_rate: number;
  latency_ms: number | null;
  requests: number;
  failures: number;
  cooldown_s: number;
  last_error: string | null;
  last_error_at: number | null;
  last_ok_at: number | null;
  killed: boolean;
}

export interface ProviderView {
  id: string;
  name: string;
  kind: string;
  is_mock: boolean;
  is_local: boolean;
  aggregator: boolean;
  /** an OpenAI-compatible server added from this dashboard */
  custom: boolean;
  base_url: string | null;
  website: string;
  models: number;
  models_available: number;
  keys: ProviderKeyView[];
  health: ProviderHealth;
  discovery: { ok: boolean; listed?: number; added?: number; hidden?: string[]; error?: string; at: number } | null;
  simulator: { outage: boolean; failure_rate: number; reject_key: boolean } | null;
}

export interface CatalogEntry {
  id: string;
  name: string;
  env: string[];
  website: string;
  aggregator: boolean;
  connected: boolean;
}

export interface ProvidersResponse {
  providers: ProviderView[];
  catalog: CatalogEntry[];
  mock_mode: boolean;
  weights: Weights;
}

export interface AdminModel {
  id: string;
  name: string;
  provider: string;
  provider_id: string;
  tier: string;
  capabilities: string[];
  description: string;
  is_mock: boolean;
  is_local: boolean;
  context_window: number;
  price_in: number;
  price_out: number;
  enabled: boolean;
  unavailable: boolean;
  /** headline score, 0–1: chat quality, or the specialty score for image/audio models */
  quality: number;
  best_task: string | null;
  /** the per-task profile the router scores with */
  quality_by_task: Record<string, number>;
  speed_tps: number;
  ttft_ms: number;
  live_success: number;
  usage_7d: {
    calls: number;
    success_rate: number | null;
    avg_latency_ms: number | null;
    avg_ttft_ms: number | null;
    cost_usd: number;
    output_tokens: number;
  } | null;
}

export interface AdminUser {
  id: string;
  email: string | null;
  name: string | null;
  plan_id: string;
  credits: number;
  is_admin: boolean;
  is_guest: boolean;
  abuse_flag: string | null;
  streak_days: number;
  tasks: number;
  signup_ip: string | null;
  created_at: string | null;
}

export interface RoutingEntry {
  id: string;
  task_id: string | null;
  intent: string;
  difficulty: string;
  confidence: number;
  method: string;
  strategy: string;
  chosen_model: string | null;
  reason: string | null;
  routing_ms: number | null;
  candidates: Candidate[] | null;
  created_at: string | null;
}

export interface ErrorsResponse {
  failed_calls: { model_id: string; provider_id: string; role: string | null; error_kind: string | null; latency_ms: number | null; task_id: string | null; created_at: string | null }[];
  health_events: { provider_id: string; kind: string; message: string | null; created_at: string | null }[];
  failed_tasks: { id: string; intent: string | null; difficulty: string | null; strategy: string | null; error: string | null; started_at: string | null }[];
}

/** One line of a launch item. ok=null: not checked yet (still blocks the item). */
export interface LaunchCheck {
  label: string;
  ok: boolean | null;
  detail: string;
  at: string | null;
}

export interface LaunchItem {
  id: string;
  title: string;
  why: string;
  checks: LaunchCheck[];
  /** The part only a person can do; ticked in the dashboard. */
  manual: string | null;
  ticked: boolean;
  ticked_at: string | null;
  ticked_by: string | null;
  done: boolean;
  actions: { id: string; label: string }[];
  links: { label: string; href: string }[];
  report: { label: string; ok: boolean }[] | null;
}

export interface LaunchResponse {
  items: LaunchItem[];
  done: number;
  total: number;
  ready: boolean;
  app_env: string;
  spend: { day_usd: number; month_usd: number; day_cap_usd: number; month_cap_usd: number; blocked: boolean };
}

export interface LaunchActionResult {
  ok: boolean;
  message: string;
  status: LaunchResponse;
}

export interface ReplayResult {
  task: { id: string; status: string; strategy: string | null; error: string | null; credits_charged: number; cost_usd: number; started_at: string | null };
  prompt: string;
  original: { intent: string; difficulty: string; chosen_model: string | null; candidates: Candidate[] | null; reason: string | null } | null;
  now: { classification: Classification; candidates: Candidate[] };
}
