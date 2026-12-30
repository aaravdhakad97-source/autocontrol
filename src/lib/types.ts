/** Shapes shared with the engine API (see engine/app/routes and engine/app/engine/events.py). */

export type Difficulty = "easy" | "medium" | "hard";

export interface ModelRef {
  id: string;
  name: string;
  provider: string;
  is_mock?: boolean;
  is_local?: boolean;
}

export interface ScoreParts {
  quality: number;
  reliability: number;
  speed: number;
  cost: number;
}

export interface Candidate extends ModelRef {
  provider_id: string;
  score: number;
  parts: ScoreParts;
  tier: string;
  reason?: string;
}

export interface Classification {
  intent: string;
  label: string;
  difficulty: Difficulty;
  confidence: number;
  method: string;
  signals: string[];
}

export type StepStatus = "pending" | "running" | "done" | "failed";

export interface PlanStep {
  id: string;
  role: string;
  title: string;
  model?: ModelRef;
  status?: StepStatus;
  ms?: number;
}

export interface Lane {
  lane: string;
  model: ModelRef;
  text: string;
  ms?: number;
  ttft_ms?: number | null;
  tokens?: number;
  error?: string;
}

export interface TraceEntry {
  ms: number;
  stage: string;
  text: string;
}

export interface MessageMeta {
  model?: ModelRef;
  models?: string[];
  intent?: string;
  intent_label?: string;
  difficulty?: Difficulty;
  confidence?: number;
  method?: string;
  signals?: string[];
  strategy?: string;
  strategy_label?: string;
  reason?: string;
  credits?: number;
  duration_ms?: number;
  routing_ms?: number;
  candidates?: Candidate[];
  weights?: Partial<ScoreParts>;
  fallbacks?: { from: string; to: string; reason: string; role: string }[];
  notes?: string[];
  trace?: TraceEntry[];
  artifact?: { type: "website"; title: string; issues?: string[] };
  lanes?: Lane[];
  images?: { url: string; mime: string; alt: string }[];
  team?: { role: string; model: string; ms: number }[];
  /** settled: a checker raised doubts, and the strongest model then kept or corrected the answer (by). */
  verification?: { ok: boolean; issues: string[]; model: string; settled?: "kept" | "corrected"; by?: string };
  /** Python/JSON blocks parsed after the answer (never run); `fixed` of the `broken` ones were repaired by `model`. */
  code_check?: { checked: number; broken: number; fixed: number; model?: string };
  /** Team mode switched on by itself because the question looked hard. */
  auto_team?: boolean;
  stopped?: boolean;
  refusal?: boolean;
  simulated?: boolean;
  /** Text files read in the browser (guests). */
  attachments?: { name: string; size: number | null }[];
  /** Uploaded files (by reference; the engine keeps one copy). */
  files?: FileRef[];
  image_files?: ImageRef[];
  /** An image from earlier in the chat, sent again so a follow-up question can see it. */
  context_images?: ImageRef[];
  mode?: string;
  /** Said in voice chat. */
  voice?: boolean;
  /** Web pages and search results the plugins gave the models, numbered as the answer cites them. */
  sources?: Source[];
  /** Plugins that ran for this answer. */
  tools?: string[];
  /** What the model thought before answering (native reasoning or its <thinking> block), and for how long. */
  thinking?: string;
  thinking_ms?: number;
  /** Skills the engine used for this answer. */
  skills?: string[];
  /** The engine's reading of the request (goal, deliverable, must-haves). */
  brief?: string;
  /** GitHub repositories attached to this message (user messages). */
  repo_ids?: string[];
  /** Agent mode: what the agent did, step by step, in its sandbox. */
  agent?: AgentRun;
}

export type AgentToolName = "run" | "write" | "read" | "browse" | "search" | "preview" | "app" | "pc" | "schedule" | "handover";

/** One tool the agent used: a command, a file it wrote or read, a page, a search or a preview. */
export interface AgentTool {
  id: string;
  tool: AgentToolName;
  input: {
    command?: string; path?: string; url?: string; query?: string; port?: string; bytes?: number; tool?: string; arguments?: string;
    /** pc: an action on the user's own computer (Lumisk Link). */
    action?: string; target?: string; cwd?: string; text?: string; keys?: string; from?: string; to?: string;
    x?: string; y?: string; title?: string; on?: string;
    /** schedule: when it runs. */
    when?: string;
  };
  status?: "running" | "done";
  ok?: boolean;
  exit_code?: number;
  timed_out?: boolean;
  output?: string;
  ms?: number;
  page?: { url: string; title: string };
  file?: { path: string; size: number };
  preview?: { url: string; port: number };
  results?: { title: string; url: string }[];
  /** pc: which computer, a screenshot it took, and the user's Allow / Deny. */
  device?: string;
  image_url?: string;
  approval?: AgentApproval;
}

export interface AgentApproval {
  id: string;
  text: string;
  state: "pending" | "allow" | "deny" | "timeout";
  /** Who it's for: the computer's or the app's name. */
  device?: string;
  /** Deleting and paying: every time needs its own OK. */
  once?: boolean;
  /** "handover": the user's turn (signing in, a code); the job waits until they say done. */
  action?: string;
}

/** One line of the agent's plan. */
export interface TodoItem {
  text: string;
  status: "open" | "doing" | "done";
}

/** A computer paired with Lumisk Link. */
export interface Device {
  id: string;
  name: string;
  platform: string;
  online: boolean;
  enabled: boolean;
  folders: string[];
  abilities: { files?: boolean; terminal?: boolean; control?: boolean };
  confirm_on_device: boolean;
  full_access: boolean;
  last_seen: string | null;
  created_at: string;
}

export interface AgentStep {
  text: string;
  model?: string;
  tools: AgentTool[];
}

export interface AgentFile {
  path: string;
  dir: boolean;
  size: number;
}

export type SandboxKind = "e2b" | "demo" | "off";

export interface AgentRun {
  todo?: TodoItem[];
  steps: AgentStep[];
  files?: AgentFile[];
  previews?: { url: string; port: number }[];
  sandbox?: SandboxKind;
}

export interface Source {
  n: number;
  title: string;
  url: string;
  kind: "search" | "page";
}

export interface FileRef {
  file_id: string;
  name: string;
  kind: string;
  size: number;
}

export interface ImageRef {
  file_id: string;
  name: string;
  width?: number | null;
  height?: number | null;
}

/** Live, not-yet-saved state of an answer while it streams. */
export interface LiveState {
  taskId?: string;
  stage: string;
  statusText: string;
  reasoning: string;
  startedAt: number;
  firstTokenAt?: number;
  classification?: Classification;
  candidates?: Candidate[];
  weights?: Partial<ScoreParts>;
  strategy?: string;
  strategyLabel?: string;
  selected?: ModelRef & { reason?: string };
  steps?: PlanStep[];
  planText?: string;
  compare?: boolean;
  lanes: Record<string, { model?: ModelRef; text: string }>;
  fallbacks: { from: ModelRef; to: ModelRef; reason: string; lane: string }[];
  images: { url: string; mime: string; alt: string }[];
  trace: TraceEntry[];
  /** Agent mode while it works. */
  agent?: AgentLive;
  /** The engine's one-line reading of what the user wants. */
  brief?: string;
  /** Skills picked for this message. */
  skills?: string[];
}

export interface SkillInfo {
  id?: string;
  slug: string;
  name: string;
  description: string;
  instructions: string;
  enabled: boolean;
  builtin: boolean;
  source_url?: string | null;
}

export interface RepoInfo {
  id: string;
  owner: string;
  repo: string;
  full_name: string;
  branch: string;
  description: string;
  language: string;
  stars: number;
  files: number;
  url: string;
  synced_at: string | null;
}

export interface AppInfo {
  id: string;
  name: string;
  slug: string;
  host: string;
  url: string;
  has_token: boolean;
  /** Connected by signing in on the app's own page. */
  signed_in: boolean;
  /** May send, post and change things without asking. */
  auto: boolean;
  enabled: boolean;
  status: string;
  tools: { name: string; description: string; asks?: boolean }[];
}

/** An app on offer. */
export interface CatalogApp {
  id: string;
  name: string;
  url: string;
  auth: "signin" | "google" | "token" | "none";
  group: string;
  about: string;
  /** False while it needs a one-time setup (Google's client ID). */
  ready: boolean;
}

export interface AgentLive {
  sandbox?: { status: "starting" | "ready" | "error" | "off"; kind: SandboxKind; message?: string };
  /** Finished steps; the step being written streams in `lanes["step<n>"]` with n = steps.length. */
  steps: AgentStep[];
  todo?: TodoItem[];
  files?: AgentFile[];
  previews: { url: string; port: number }[];
}

export interface ChatError {
  code: string;
  message: string;
  retryable?: boolean;
  upgrade?: boolean;
  /** The model the user picked couldn't answer: offer to send the same message with Auto. */
  pickAuto?: boolean;
  /** "request": refused before streaming (nothing saved); "stream": failed mid-answer (your message was saved). */
  phase?: "request" | "stream";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  meta: MessageMeta;
  created_at?: string | null;
  status?: "streaming" | "done" | "error";
  error?: ChatError;
  live?: LiveState;
}

export interface Subscription {
  plan_id: string;
  interval: string;
  status: string;
  provider: string;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
}

export interface User {
  id: string;
  email: string | null;
  name: string | null;
  is_guest: boolean;
  is_admin: boolean;
  /** False for people who sign in with Google or an emailed link. */
  has_password?: boolean;
  email_verified: boolean;
  /** The account must confirm its email before it can use credits. */
  needs_verification: boolean;
  plan_id: string;
  plan_name: string;
  model_tiers: string[];
  team_mode: boolean;
  /** Hard questions use Team mode by themselves (the user's switch in Settings). */
  auto_team?: boolean;
  /** This plan and server allow automatic Team mode (paid plans). */
  auto_team_available?: boolean;
  /** Custom instructions every answer follows (Settings → Custom instructions). */
  instructions?: string;
  credits: number;
  allowance: number;
  trial_remaining: number | null;
  streak_days: number;
  referral_code: string | null;
  created_at: string | null;
  subscription: Subscription | null;
}

export interface Conversation {
  id: string;
  title: string;
  mode: string;
  pinned: boolean;
  share_id: string | null;
  project_id?: string | null;
  /** Not in the history, and deleted when you leave it (or within a day). */
  temporary?: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  instructions: string;
  starred: boolean;
  chats: number;
  docs: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface ProjectDoc {
  id: string;
  name: string;
  size: number;
  created_at: string | null;
}

export interface LibraryItem {
  kind: "website" | "image" | "files";
  title: string;
  chat: string;
  conversation_id: string;
  message_id: string;
  created_at: string | null;
  url?: string;
  files?: string[];
}

export interface PublicModel {
  id: string;
  name: string;
  provider: string;
  provider_id: string;
  tier: string;
  capabilities: string[];
  description: string;
  is_mock: boolean;
  is_local: boolean;
  status: string;
  locked: boolean;
  context_window: number;
  price_in: number;
  price_out: number;
}

export interface Plan {
  id: string;
  name: string;
  price_month: number;
  price_year: number;
  /** In rupees, in paise. */
  inr_month: number;
  inr_year: number;
  monthly_credits: number;
  signup_credits: number;
  daily_credits: number;
  model_tiers: string[];
  max_output_tokens: number;
  team_mode: boolean;
  blurb: string;
  features: string[];
  popular: boolean;
  per_seat: boolean;
}

export interface Topup {
  id: string;
  credits: number;
  price_cents: number;
  price_inr: number;
  label: string;
}

export interface PlansResponse {
  plans: Plan[];
  topups: Topup[];
  credit_costs: Record<string, number>;
  strategy_min: Record<string, number>;
  usd_per_credit: number;
  referral_credits: number;
  stripe_enabled: boolean;
  /** A Stripe test key: no real money moves. */
  stripe_test: boolean;
  /** UPI payments work. */
  upi: boolean;
  /** The most UPI can renew by itself, in paise. */
  upi_autopay_max: number;
  test_mode: boolean;
}

export interface RoutePreview {
  classification: Classification;
  strategy: string;
  strategy_label: string;
  candidates: Candidate[];
  picked: Candidate | null;
  routing_ms: number;
  mock_mode: boolean;
}

export interface EngineStats {
  tasks_total: number;
  tasks_24h: number;
  avg_routing_ms: number | null;
  models_connected: number;
  providers_connected: number;
  mock_mode: boolean;
}
