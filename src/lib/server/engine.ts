/**
 * Calls from Next.js server code (server components, route handlers) straight to the engine.
 *
 * Only import this from server code: it sends the internal proxy secret. (Next.js never puts variables
 * without the NEXT_PUBLIC_ prefix into browser bundles, so a wrong import would fail closed, not leak.)
 */
import { cookies, headers } from "next/headers";
import { cache } from "react";

const ENGINE_URL = (process.env.ENGINE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
const SESSION_COOKIE = "ai_session";

async function ask(path: string, timeoutMs: number): Promise<Record<string, unknown> | null> {
  if (!(await cookies()).has(SESSION_COOKIE)) return null;
  const cookie = (await headers()).get("cookie");
  if (!cookie) return null;
  const forward: Record<string, string> = { cookie };
  const secret = process.env.INTERNAL_PROXY_SECRET;
  if (secret) forward["x-internal-secret"] = secret;
  try {
    const res = await fetch(`${ENGINE_URL}${path}`, { headers: forward, cache: "no-store", signal: AbortSignal.timeout(timeoutMs) });
    return res.ok ? ((await res.json()) as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/** Signed in (not a guest)? Asked with a short limit: if the engine is slow, the front page shows instead. */
export async function isMemberSession(): Promise<boolean> {
  return (await ask("/auth/peek", 2_500))?.member === true;
}

/**
 * True only for a signed-in admin. Fails closed: no session, a refused session, an error or an engine
 * that doesn't answer within a few seconds all mean "no". Asked once per request (page and title share it).
 */
export const isAdminSession = cache(async function isAdminSession(): Promise<boolean> {
  return (await ask("/admin/whoami", 8_000))?.admin === true;
});
