"use client";
/**
 * Client side of the chat: sends a message, reads the SSE stream and turns engine events
 * into message state. Tokens are buffered and flushed every ~60 ms so long answers don't
 * re-render on every chunk. Used by both the full chat app and the landing-page demo.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, streamChat } from "./api";
import { ROLE_LABEL } from "./format";
import type {
  AgentFile, AgentLive, AgentTool, TodoItem, Candidate, ChatError, ChatMessage, Classification, LiveState, MessageMeta, ModelRef, PlanStep, ScoreParts,
} from "./types";

const TOOL_OUTPUT_CAP = 30_000;

function agentOf(live: LiveState): AgentLive {
  return live.agent ?? { steps: [], previews: [] };
}

/** Patch one tool of the step being run (the last one). */
function patchTool(agent: AgentLive, id: string, patch: (tool: AgentTool) => AgentTool): AgentLive {
  const steps = [...agent.steps];
  const last = steps[steps.length - 1];
  if (!last) return agent;
  steps[steps.length - 1] = { ...last, tools: last.tools.map((t) => (t.id === id ? patch(t) : t)) };
  return { ...agent, steps };
}

/** Refusals that are about the model the user picked: Auto can still answer. */
const PICK_AUTO_CODES = new Set(["model_cant_see", "model_unavailable", "model_failed"]);

export interface OutgoingAttachment {
  name: string;
  content: string;
  size: number;
}

/** A file already uploaded to the engine (POST /files), sent by id. */
export interface SentFile {
  id: string;
  name: string;
  kind: string;
  size: number;
  width?: number | null;
  height?: number | null;
}

export interface SendOptions {
  message: string;
  mode?: string;
  team?: boolean;
  model?: string | null;
  attachments?: OutgoingAttachment[];
  files?: SentFile[];
  regenerate?: boolean;
  /** With regenerate: the last message is replaced by `message` before it is answered again. */
  edit?: boolean;
  /** A new chat that stays out of the history. */
  temporary?: boolean;
  /** Sent from voice chat: the engine answers in a short, spoken style. */
  voice?: boolean;
  /** A new chat started from a project's page belongs to that project. */
  projectId?: string | null;
  /** Answer style: normal, concise, explanatory or formal. */
  style?: string;
  /** Connected GitHub repositories the engine should read for this message. */
  repoIds?: string[];
}

export interface DoneInfo {
  message_id: string;
  conversation_id: string;
  content?: string;
  credits_charged: number;
  balance: number;
  trial_remaining: number | null;
  low_credits: boolean;
  duration_ms: number;
}

export interface BlockedInfo {
  status: number;
  code: string;
  message: string;
  data: Record<string, unknown>;
}

interface Callbacks {
  onMeta?: (data: { conversation_id: string; title: string; new_conversation: boolean; trial_remaining: number | null; temporary?: boolean }) => void;
  onDone?: (info: DoneInfo) => void;
  onError?: (error: ChatError & { balance?: number; trial_remaining?: number | null }) => void;
  /** Request refused before streaming (no credits, trial over, plan lock, rate limit…). */
  onBlocked?: (info: BlockedInfo) => void;
}

const FLUSH_MS = 60;

/** The browser's IANA time zone (for the Date & time plugin), if it is a well-formed name. */
function browserTimeZone(): string | null {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return zone && /^[A-Za-z0-9_+\-/]{1,64}$/.test(zone) ? zone : null;
  } catch {
    return null;
  }
}

export function newLive(): LiveState {
  return { stage: "starting", statusText: "Reading your message…", reasoning: "", startedAt: Date.now(), lanes: {}, fallbacks: [], images: [], trace: [] };
}

type Data = Record<string, unknown>;

function laneText(live: LiveState, lane: string): string {
  return live.lanes[lane]?.text ?? "";
}

function withLane(live: LiveState, lane: string, patch: Partial<{ model: ModelRef; text: string }>): LiveState {
  const current = live.lanes[lane] ?? { text: "" };
  return { ...live, lanes: { ...live.lanes, [lane]: { ...current, ...patch } } };
}

function appendTokens(msg: ChatMessage, buffer: Record<string, string>): ChatMessage {
  if (!msg.live) return msg;
  let live = msg.live;
  let content = msg.content;
  for (const [lane, text] of Object.entries(buffer)) {
    live = withLane(live, lane, { text: laneText(live, lane) + text });
    if (lane === "main") content += text;
  }
  if (!live.firstTokenAt) live = { ...live, firstTokenAt: Date.now() };
  return { ...msg, content, live };
}

/** Pure reducer: one engine event -> next message state. */
export function applyEvent(msg: ChatMessage, event: string, data: Data): ChatMessage {
  const live = msg.live ?? newLive();
  switch (event) {
    case "meta":
      return { ...msg, live: { ...live, taskId: String(data.task_id ?? ""), strategy: String(data.strategy ?? "") } };
    case "routing":
      if (data.stage === "classified") {
        const classification: Classification = {
          intent: String(data.intent),
          label: String(data.label),
          difficulty: data.difficulty as Classification["difficulty"],
          confidence: Number(data.confidence ?? 0),
          method: String(data.method ?? ""),
          signals: (data.signals as string[]) ?? [],
        };
        return { ...msg, live: { ...live, classification, stage: "routing" } };
      }
      return {
        ...msg,
        live: {
          ...live,
          candidates: (data.candidates as Candidate[]) ?? [],
          weights: data.weights as Partial<ScoreParts>,
          strategy: String(data.strategy ?? live.strategy ?? ""),
          strategyLabel: String(data.strategy_label ?? ""),
        },
      };
    case "model_selected": {
      const lane = String(data.lane ?? "main");
      const model = data.model as ModelRef;
      let next = withLane(live, lane, { model });
      if (lane === "main") next = { ...next, selected: { ...model, reason: String(data.reason ?? "") } };
      return { ...msg, live: next };
    }
    case "thinking": {
      const stage = String(data.stage ?? "");
      if (stage === "reasoning") {
        return { ...msg, live: { ...live, reasoning: (live.reasoning + String(data.reasoning ?? "")).slice(-6000) } };
      }
      const entry = { ms: Number(data.ms ?? 0), stage, text: String(data.text ?? "") };
      return { ...msg, live: { ...live, stage, statusText: entry.text, trace: [...live.trace, entry].slice(-40) } };
    }
    case "plan": {
      const previous = new Map((live.steps ?? []).map((s) => [s.id, s]));
      const steps: PlanStep[] = ((data.steps as PlanStep[]) ?? []).map((s) => ({
        ...s,
        status: previous.get(s.id)?.status ?? "pending",
        ms: previous.get(s.id)?.ms,
      }));
      for (const old of live.steps ?? []) if (!steps.some((s) => s.id === old.id)) steps.push(old);
      return {
        ...msg,
        live: { ...live, steps, planText: typeof data.text === "string" ? data.text : live.planText, compare: Boolean(data.compare) || live.compare },
      };
    }
    case "subtask": {
      const id = String(data.id);
      const steps = [...(live.steps ?? [])];
      const index = steps.findIndex((s) => s.id === id);
      const role = String(data.role ?? "");
      const patch: Partial<PlanStep> = {
        status: data.status as PlanStep["status"],
        ...(data.model ? { model: data.model as ModelRef } : {}),
        ...(data.ms !== undefined ? { ms: Number(data.ms) } : {}),
      };
      if (index >= 0) steps[index] = { ...steps[index], ...patch };
      else steps.push({ id, role, title: ROLE_LABEL[role] ?? role, ...patch });
      return { ...msg, live: { ...live, steps } };
    }
    case "replace": {
      const lane = String(data.lane ?? "main");
      const text = String(data.text ?? "");
      return { ...msg, content: lane === "main" ? text : msg.content, live: withLane(live, lane, { text }) };
    }
    case "fallback": {
      const lane = String(data.lane ?? "main");
      const reset = Boolean(data.reset);
      const to = data.to as ModelRef;
      let next = reset ? withLane(live, lane, { text: "" }) : live;
      next = withLane(next, lane, { model: to });
      next = {
        ...next,
        stage: "switching",
        fallbacks: [...next.fallbacks, { from: data.from as ModelRef, to, reason: String(data.reason ?? ""), lane }],
        ...(lane === "main" ? { selected: { ...to, reason: "backup model" } } : {}),
      };
      return { ...msg, content: reset && lane === "main" ? "" : msg.content, live: next };
    }
    case "image":
      return {
        ...msg,
        live: { ...live, images: [...live.images, { url: String(data.url), mime: String(data.mime ?? ""), alt: String(data.alt ?? "") }] },
      };
    case "brief":
      return { ...msg, live: { ...live, brief: String(data.goal ?? "") || undefined } };
    case "skills":
      return { ...msg, live: { ...live, skills: (data.names as string[]) ?? [] } };
    // ---- Agent mode
    case "sandbox": {
      const sandbox = { status: data.status, kind: data.kind, message: data.message } as AgentLive["sandbox"];
      return { ...msg, live: { ...live, agent: { ...agentOf(live), sandbox } } };
    }
    case "agent_step": {
      const agent = agentOf(live);
      const step = { text: String(data.text ?? ""), model: (data.model as ModelRef | undefined)?.name, tools: [] };
      return { ...msg, live: { ...live, agent: { ...agent, steps: [...agent.steps, step] } } };
    }
    case "tool_call": {
      const agent = agentOf(live);
      const steps = [...agent.steps];
      const last = steps[steps.length - 1] ?? { text: "", tools: [] };
      const tool = { id: String(data.id), tool: data.tool, input: data.input ?? {}, status: "running", output: "" } as AgentTool;
      steps[Math.max(0, steps.length - 1)] = { ...last, tools: [...last.tools, tool] };
      return { ...msg, live: { ...live, agent: { ...agent, steps } } };
    }
    case "tool_output": {
      const text = String(data.text ?? "");
      const agent = patchTool(agentOf(live), String(data.id), (t) => ({ ...t, output: ((t.output ?? "") + text).slice(-TOOL_OUTPUT_CAP) }));
      return { ...msg, live: { ...live, agent } };
    }
    case "tool_result": {
      let agent = patchTool(agentOf(live), String(data.id), (t) => ({ ...t, ...(data as Partial<AgentTool>), status: "done" }));
      const preview = data.preview as { url: string; port: number } | undefined;
      if (preview) agent = { ...agent, previews: [...agent.previews, preview] };
      return { ...msg, live: { ...live, agent } };
    }
    case "approval": {
      const approval = {
        id: String(data.approval_id), text: String(data.text ?? ""), state: "pending", device: String(data.device ?? ""), once: Boolean(data.once), action: String(data.action ?? ""),
      } as const;
      return { ...msg, live: { ...live, agent: patchTool(agentOf(live), String(data.id), (t) => ({ ...t, approval })) } };
    }
    case "approval_result": {
      const state = (["allow", "deny", "timeout"].includes(String(data.decision)) ? data.decision : "deny") as "allow" | "deny" | "timeout";
      const agent = patchTool(agentOf(live), String(data.id), (t) => (t.approval ? { ...t, approval: { ...t.approval, state } } : t));
      return { ...msg, live: { ...live, agent } };
    }
    case "todo":
      return { ...msg, live: { ...live, agent: { ...agentOf(live), todo: (data.items as TodoItem[]) ?? [] } } };
    case "files":
      return { ...msg, live: { ...live, agent: { ...agentOf(live), files: (data.entries as AgentFile[]) ?? [] } } };
    case "done": {
      const meta = (data.meta as MessageMeta) ?? {};
      const content = typeof data.content === "string" && data.content ? data.content : msg.content;
      return { ...msg, id: String(data.message_id ?? msg.id), content, meta, status: "done", live: undefined };
    }
    case "error":
      return {
        ...msg,
        status: "error",
        error: {
          code: String(data.code ?? "error"),
          message: String(data.message ?? "Something went wrong."),
          retryable: Boolean(data.retryable),
          upgrade: Boolean(data.upgrade),
          pickAuto: Boolean(data.pick_auto),
          phase: "stream",
        },
        live: msg.live ? { ...msg.live, stage: "error" } : undefined,
      };
    default:
      return msg;
  }
}

export function useChatEngine(conversationId: string | null, callbacks: Callbacks = {}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const conversation = useRef<string | null>(conversationId);
  const liveId = useRef<string | null>(null);
  const pending = useRef<Record<string, string>>({});
  const timer = useRef(0);
  const abort = useRef<AbortController | null>(null);
  const taskId = useRef<string | null>(null);
  const cb = useRef(callbacks);
  cb.current = callbacks;

  useEffect(() => {
    conversation.current = conversationId;
  }, [conversationId]);

  useEffect(
    () => () => {
      // Leaving the page doesn't cancel the job: the engine finishes and saves the answer.
      abort.current?.abort();
      window.clearTimeout(timer.current);
    },
    [],
  );

  const update = useCallback((fn: (msg: ChatMessage) => ChatMessage) => {
    const id = liveId.current;
    if (!id) return;
    setMessages((list) => list.map((m) => (m.id === id ? fn(m) : m)));
  }, []);

  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = 0;
    const buffer = pending.current;
    if (!Object.keys(buffer).length) return;
    pending.current = {};
    update((m) => appendTokens(m, buffer));
  }, [update]);

  const handle = useCallback(
    (event: string, data: Data) => {
      if (event === "token") {
        const lane = String(data.lane ?? "main");
        pending.current[lane] = (pending.current[lane] ?? "") + String(data.text ?? "");
        if (!timer.current) timer.current = window.setTimeout(flush, FLUSH_MS);
        return;
      }
      flush();
      if (event === "meta") {
        taskId.current = String(data.task_id ?? "");
        if (data.conversation_id) conversation.current = String(data.conversation_id);
        cb.current.onMeta?.(data as never);
      }
      update((m) => applyEvent(m, event, data));
      // Keep the local id in sync once the engine assigns the real one.
      if (event === "done" && data.message_id) liveId.current = String(data.message_id);
      if (event === "done") cb.current.onDone?.(data as unknown as DoneInfo);
      if (event === "error") cb.current.onError?.(data as never);
    },
    [flush, update],
  );

  const send = useCallback(
    async (opts: SendOptions) => {
      if (liveId.current) return;
      const stamp = Date.now();
      const assistantId = `local-a-${stamp}`;
      const assistant: ChatMessage = { id: assistantId, role: "assistant", content: "", meta: {}, status: "streaming", live: newLive() };
      const user: ChatMessage = {
        id: `local-u-${stamp}`,
        role: "user",
        content: opts.message,
        meta: {
          mode: opts.mode,
          attachments: opts.attachments?.map((a) => ({ name: a.name, size: a.size })),
          files: opts.files?.filter((f) => f.kind !== "image").map((f) => ({ file_id: f.id, name: f.name, kind: f.kind, size: f.size })),
          image_files: opts.files
            ?.filter((f) => f.kind === "image")
            .map((f) => ({ file_id: f.id, name: f.name, width: f.width, height: f.height })),
          voice: opts.voice || undefined,
        },
        status: "done",
      };
      liveId.current = assistantId;
      taskId.current = null;
      setMessages((list) => {
        if (!opts.regenerate) return [...list, user, assistant];
        const lastUser = list.map((m) => m.role).lastIndexOf("user");
        const kept = list.slice(0, lastUser + 1);
        if (opts.edit && lastUser >= 0) kept[lastUser] = { ...kept[lastUser], content: opts.message };
        return [...kept, assistant];
      });
      setBusy(true);
      const controller = new AbortController();
      abort.current = controller;
      try {
        await streamChat(
          {
            message: opts.message,
            conversation_id: conversation.current,
            mode: opts.mode ?? "auto",
            team: Boolean(opts.team),
            model: opts.model || null,
            attachments: opts.attachments ?? [],
            file_ids: opts.regenerate ? [] : (opts.files ?? []).map((f) => f.id),
            regenerate: Boolean(opts.regenerate),
            edit: opts.regenerate && opts.edit ? true : undefined,
            temporary: !conversation.current && opts.temporary ? true : undefined,
            tz: browserTimeZone(),
            voice: Boolean(opts.voice),
            project_id: conversation.current ? undefined : opts.projectId || undefined,
            style: opts.style && opts.style !== "normal" ? opts.style : undefined,
            repo_ids: opts.repoIds?.length ? opts.repoIds.slice(0, 3) : undefined,
          },
          handle,
          controller.signal,
        );
        flush();
        // Stream closed without a final event (network drop or server restart).
        update((m) =>
          m.status === "streaming"
            ? {
                ...m,
                status: "error",
                live: undefined,
                error: {
                  code: "disconnected",
                  message: "The connection dropped. If the answer was finished it will appear in your history.",
                  retryable: true,
                  phase: "stream",
                },
              }
            : m,
        );
      } catch (err) {
        flush();
        if (controller.signal.aborted) return;
        if (err instanceof ApiError) {
          cb.current.onBlocked?.({ status: err.status, code: err.code, message: err.message, data: err.data });
          update((m) => ({
            ...m,
            status: "error",
            live: undefined,
            error: {
              code: err.code,
              message: err.message,
              retryable: err.status === 429 || err.status >= 500,
              upgrade: Boolean(err.data.upgrade) || err.code === "trial_over",
              pickAuto: PICK_AUTO_CODES.has(err.code),
              phase: "request",
            },
          }));
        } else {
          update((m) => ({
            ...m,
            status: "error",
            live: undefined,
            error: { code: "network", message: "Couldn't reach the server. Check your connection and try again.", retryable: true, phase: "request" },
          }));
        }
      } finally {
        liveId.current = null;
        abort.current = null;
        setBusy(false);
      }
    },
    [flush, handle, update],
  );

  const stop = useCallback(async () => {
    const id = taskId.current;
    if (!id) {
      abort.current?.abort();
      return;
    }
    try {
      const res = await api<{ stopped: boolean }>(`/chat/stop/${id}`, { method: "POST" });
      if (!res.stopped) abort.current?.abort();
    } catch {
      abort.current?.abort();
    }
  }, []);

  const reset = useCallback((list: ChatMessage[] = []) => {
    abort.current?.abort();
    liveId.current = null;
    pending.current = {};
    setMessages(list);
    setBusy(false);
  }, []);

  return { messages, setMessages, busy, send, stop, reset, conversationRef: conversation };
}
