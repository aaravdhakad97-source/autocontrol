/** Browser-side client for the engine (always through the same-origin /api/engine proxy). */

export const ENGINE_BASE = "/api/engine";

export class ApiError extends Error {
  status: number;
  code: string;
  data: Record<string, unknown>;

  constructor(status: number, code: string, message: string, data: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

type ApiInit = Omit<RequestInit, "body"> & { json?: unknown; body?: BodyInit | null };

async function errorFrom(res: Response): Promise<ApiError> {
  let data: Record<string, unknown> = {};
  try {
    const body = await res.json();
    data = (body?.error as Record<string, unknown>) ?? {};
  } catch {
    /* not JSON (e.g. the engine is offline and the proxy answered) */
  }
  const fallback =
    res.status === 502 || res.status === 503
      ? "The engine isn't reachable. Is it running? (npm run dev starts it)"
      : "Something went wrong. Please try again.";
  return new ApiError(res.status, String(data.code ?? "error"), String(data.message ?? fallback), data);
}

export async function api<T>(path: string, init: ApiInit = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(`${ENGINE_BASE}${path}`, {
    method: json !== undefined ? "POST" : "GET",
    ...rest,
    headers: { ...(json !== undefined ? { "content-type": "application/json" } : {}), ...(headers ?? {}) },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
    credentials: "same-origin",
    cache: "no-store",
    // A hung request must never leave the UI waiting forever.
    signal: rest.signal ?? AbortSignal.timeout(45_000),
  });
  if (!res.ok) throw await errorFrom(res);
  return (await res.json()) as T;
}

export type StreamHandler = (event: string, data: Record<string, unknown>) => void;

/** POST /chat and parse the Server-Sent Events stream. Resolves when the stream ends. */
export async function streamChat(body: Record<string, unknown>, onEvent: StreamHandler, signal?: AbortSignal): Promise<void> {
  const res = await fetch(`${ENGINE_BASE}/chat`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(body),
    credentials: "same-origin",
    cache: "no-store",
    signal,
  });
  if (!res.ok || !res.body) throw await errorFrom(res);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let cut = buffer.indexOf("\n\n");
    while (cut >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let name = "";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) name = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (name && data) {
        try {
          onEvent(name, JSON.parse(data));
        } catch {
          /* ignore a malformed event rather than killing the stream */
        }
      }
      cut = buffer.indexOf("\n\n");
    }
  }
}
