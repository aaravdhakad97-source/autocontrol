/**
 * Agent mode helpers: hide tool tags while a step streams (mirrors engine/app/agent/protocol.py), and
 * gather what a conversation's agent runs did for the Computer panel (Terminal, Browser, Files).
 */
import type { AgentFile, AgentStep, AgentTool, ChatMessage, SandboxKind } from "./types";

const TOOL_TAG =
  /<run>[\s\S]*?<\/run>|<write\s+path\s*=\s*["'][^"'\n]+["']\s*>[\s\S]*?<\/write>|<read\s+path\s*=\s*["'][^"'\n]+["']\s*\/?>(?:\s*<\/read>)?|<browse\s+url\s*=\s*["'][^"'\n]+["']\s*\/?>(?:\s*<\/browse>)?|<search>[\s\S]*?<\/search>|<preview\s+port\s*=\s*["'][^"'\n]+["']\s*\/?>(?:\s*<\/preview>)?|<app\s+tool\s*=[^>]*>[\s\S]*?<\/app>|<pc\b[^>]*?\/>|<pc\b[^>]*>[\s\S]*?<\/pc>|<schedule\b[^>]*>[\s\S]*?<\/schedule>|<handover>[\s\S]*?<\/handover>|<\/?tell>|<plan>[\s\S]*?<\/plan>|<done\b[^>]*>(?:\s*\d*\s*<\/done>)?/gi;

/** The control marks some open models write around their thoughts and tool calls. */
const OWN_MARKS =
  /<\|channel\|>\s*analysis[\s\S]*?(?:<\|end\|>|$)|(?:<\|start\|>\s*\w*\s*)?<\|channel\|>\s*\w*\s*to=[\s\S]*?(?:<\|call\|>|$)|<\|start\|>\s*\w*|<\|channel\|>\s*\w*|<\|[a-z_]{2,20}\|>|<\|[a-z_]*\|?$/gi;

/** A step's text as it streams: complete tags and a tag still being written are hidden. */
export function stripToolTags(text: string): string {
  return text
    .replace(OWN_MARKS, "")
    .replace(TOOL_TAG, "")
    .replace(/<(run|write|read|browse|search|preview|app|pc|schedule|handover|plan|done)\b[\s\S]*$/i, "")
    .replace(/```[\w+-]*\s*```/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

/** The steps of one message: saved ones, or the live ones while it works. */
export function stepsOf(message: ChatMessage): AgentStep[] {
  return message.live?.agent?.steps ?? message.meta.agent?.steps ?? [];
}

export function isAgentMessage(message: ChatMessage): boolean {
  return Boolean(message.meta.agent || message.live?.agent || (message.meta.strategy ?? message.live?.strategy) === "agent");
}

export interface ComputerState {
  /** Every tool every run used, oldest first. */
  tools: AgentTool[];
  commands: AgentTool[];
  pages: AgentTool[];
  previews: { url: string; port: number }[];
  files: AgentFile[];
  sandbox: SandboxKind | null;
  /** A run is going on right now. */
  working: boolean;
}

export function collectComputer(messages: ChatMessage[]): ComputerState {
  const tools: AgentTool[] = [];
  const previews: { url: string; port: number }[] = [];
  let files: AgentFile[] = [];
  let sandbox: SandboxKind | null = null;
  let working = false;
  for (const m of messages) {
    if (m.role !== "assistant" || !isAgentMessage(m)) continue;
    const run: { steps?: AgentStep[]; files?: AgentFile[]; previews?: { url: string; port: number }[] } =
      m.live?.agent ?? m.meta.agent ?? {};
    for (const step of run.steps ?? []) tools.push(...step.tools);
    previews.push(...(run.previews ?? []));
    if (run.files) files = run.files;
    const kind = m.live?.agent?.sandbox?.kind ?? m.meta.agent?.sandbox;
    if (kind) sandbox = kind;
    if (m.status === "streaming") working = true;
  }
  return {
    tools,
    commands: tools.filter((t) => t.tool === "run"),
    pages: tools.filter((t) => t.tool === "browse" && t.page),
    previews,
    files,
    sandbox,
    working,
  };
}

export const SANDBOX_LABEL: Record<SandboxKind, string> = {
  e2b: "Private sandbox",
  demo: "Demo sandbox (files only)",
  off: "No sandbox",
};

/** What a tool did, as a short phrase for its row. */
export function toolSummary(tool: AgentTool): { verb: string; detail: string } {
  const input = tool.input ?? {};
  switch (tool.tool) {
    case "run":
      return { verb: tool.status === "running" ? "Running" : "Ran", detail: input.command ?? "" };
    case "write":
      return { verb: "Wrote", detail: input.path ?? "" };
    case "read":
      return { verb: "Read", detail: input.path ?? "" };
    case "browse":
      return { verb: tool.status === "running" ? "Opening" : "Opened", detail: tool.page?.title || input.url || "" };
    case "search":
      return { verb: "Searched", detail: input.query ?? "" };
    case "preview":
      return { verb: "Previewed", detail: `port ${input.port ?? ""}` };
    case "app":
      return { verb: askedVerb(tool, tool.status === "running" ? "Using" : "Used"), detail: appAction(input.tool ?? "") };
    case "schedule":
      return { verb: askedVerb(tool, tool.status === "running" ? "Scheduling" : "Scheduled"), detail: input.when ? `every ${input.when}`.replace("every once", "once") : "a task" };
    case "pc":
      return pcSummary(tool);
    case "handover":
      return { verb: tool.approval?.state === "pending" ? "Your turn:" : tool.approval?.state === "allow" ? "You did:" : "Not done:", detail: input.text ?? "" };
    default:
      return { verb: "Used", detail: "" };
  }
}

/** "gmail.send_message" as "Gmail: send message". */
function appAction(name: string): string {
  const [app, ...rest] = name.split(".");
  const nice = (s: string) => s.replace(/[_-]+/g, " ").trim();
  return rest.length ? `${nice(app).replace(/^./, (c) => c.toUpperCase())}: ${nice(rest.join("."))}` : nice(name);
}

/** What happened to an action that needed the user's OK, or `done` when it didn't. */
function askedVerb(tool: AgentTool, done: string): string {
  if (tool.approval?.state === "pending") return "Needs your OK:";
  return tool.approval && tool.approval.state !== "allow" ? "Skipped" : done;
}

export function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}


const PC_VERB: Record<string, [string, string]> = {
  list: ["Listing", "Listed"],
  read: ["Reading", "Read"],
  write: ["Writing", "Wrote"],
  mkdir: ["Creating folder", "Created folder"],
  move: ["Moving", "Moved"],
  delete: ["Recycling", "Recycled"],
  run: ["Running", "Ran"],
  open: ["Opening", "Opened"],
  screen: ["Looking at", "Looked at"],
  click: ["Clicking", "Clicked"],
  tap: ["Tapping", "Tapped"],
  press: ["Pressing", "Pressed"],
  fill: ["Filling in", "Filled in"],
  see: ["Looking at", "Looked at"],
  type: ["Typing", "Typed"],
  keys: ["Pressing", "Pressed"],
  windows: ["Checking", "Checked"],
  focus: ["Switching to", "Switched to"],
};

/** An action on the user's own computer (Lumisk Link), in words. */
function pcSummary(tool: AgentTool): { verb: string; detail: string } {
  const input = tool.input ?? {};
  const action = input.action ?? "";
  const [running, done] = PC_VERB[action] ?? ["Using", "Used"];
  const verb = askedVerb(tool, tool.status === "running" ? running : done);
  const detail =
    action === "move" ? `${input.from ?? ""} → ${input.to ?? ""}`
    : action === "run" ? input.command ?? ""
    : action === "open" ? input.target ?? ""
    : action === "screen" ? `the screen${tool.device ? ` on ${tool.device}` : ""}`
    : action === "click" ? `${input.x}, ${input.y}`
    : action === "type" ? input.text ?? ""
    : action === "keys" ? input.keys ?? ""
    : action === "windows" ? "open windows"
    : action === "focus" ? input.title ?? ""
    : action === "tap" || action === "press" || action === "fill" ? input.on ?? ""
    : input.path ?? "";
  return { verb, detail };
}