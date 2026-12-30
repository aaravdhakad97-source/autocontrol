/**
 * Send browser errors to the engine (POST /telemetry/client-error), which logs them and
 * forwards them to Sentry when SENTRY_DSN is set. The engine scrubs keys and emails again.
 * Only the error text, the stack and the page path are sent: never page content or input.
 */
const sent = new Set<string>();
let budget = 15; // per page load

export function reportError(error: unknown, kind = "error", digest = "") {
  if (typeof window === "undefined" || budget <= 0) return;
  const err = error instanceof Error ? error : new Error(typeof error === "string" ? error : "Unknown error");
  const message = (err.message || String(error)).slice(0, 500);
  // Ignore noise from browser extensions and aborted requests.
  if (/ResizeObserver loop|AbortError|The user aborted|chrome-extension:|moz-extension:/i.test(`${message} ${err.stack ?? ""}`)) return;
  const key = `${kind}:${message}`;
  if (sent.has(key)) return;
  sent.add(key);
  budget -= 1;
  const body = JSON.stringify({
    kind,
    message,
    stack: (err.stack ?? "").slice(0, 4000),
    path: window.location.pathname,
    digest: digest.slice(0, 100),
  });
  try {
    void fetch("/api/engine/telemetry/client-error", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body,
      keepalive: true,
      credentials: "same-origin",
    }).catch(() => undefined);
  } catch {
    /* reporting must never throw */
  }
}
