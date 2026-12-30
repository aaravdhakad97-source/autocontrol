/**
 * Same-origin proxy: browser -> Next.js (/api/engine/*) -> FastAPI engine.
 *
 * - The browser never talks to the engine directly and never sees provider keys.
 * - Adds the shared INTERNAL_PROXY_SECRET so the engine only trusts our own proxy
 *   (and only then trusts X-Forwarded-For for rate limiting).
 * - Streams responses through untouched, so Server-Sent Events arrive token by token.
 */
import type { NextRequest } from "next/server";
import { clientIp, crossSite } from "@/lib/server/request";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const maxDuration = 300; // on Vercel: long answers keep streaming (the engine ends its work before this)

const ENGINE_URL = (process.env.ENGINE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
const SECRET = process.env.INTERNAL_PROXY_SECRET || "";

// x-device-token: Lumisk Link on a paired computer (engine/app/routes/devices.py).
const REQUEST_HEADERS = ["accept", "accept-language", "content-type", "cookie", "stripe-signature", "user-agent", "x-device-token"];
const RESPONSE_HEADERS = [
  "cache-control",
  "content-disposition",
  "content-security-policy",
  "content-type",
  "retry-after",
  "x-accel-buffering",
  "x-content-type-options",
];
const SAFE_SEGMENT = /^[A-Za-z0-9._~-]+$/;
// Never reachable through the website: the API docs list every route the engine has.
const BLOCKED_ROOTS = new Set(["docs", "redoc", "openapi.json"]);
const RESTART_GRACE_MS = 20_000;
// Bodies are buffered here before they reach the engine, so cap them by route.
const MB = 1024 * 1024;
const DEFAULT_BODY_LIMIT = 8 * MB;
const BODY_LIMITS: Record<string, number> = { files: 100 * MB, voice: 26 * MB };

function tooLarge(limit: number): Response {
  return Response.json(
    { error: { code: "too_large", message: `That request is too large (max ${Math.round(limit / MB)} MB).` } },
    { status: 413 },
  );
}

type RouteContext = { params: Promise<{ path: string[] }> };

function connectionRefused(err: unknown): boolean {
  let current: unknown = err;
  for (let depth = 0; depth < 4 && current; depth++) {
    if ((current as { code?: string }).code === "ECONNREFUSED") return true;
    current = (current as { cause?: unknown }).cause;
  }
  return false;
}

function offline(): Response {
  return Response.json(
    {
      error: {
        code: "engine_offline",
        message: "The engine isn't reachable right now. Running locally? Start everything with `npm run dev`.",
      },
    },
    { status: 503 },
  );
}

async function proxy(req: NextRequest, ctx: RouteContext): Promise<Response> {
  const { path } = await ctx.params;
  if (
    !path?.length ||
    BLOCKED_ROOTS.has(path[0].toLowerCase()) ||
    path.some((segment) => !SAFE_SEGMENT.test(segment) || segment === "." || segment === "..")
  ) {
    return Response.json({ error: { code: "not_found", message: "Not found." } }, { status: 404 });
  }

  if (crossSite(req, process.env)) {
    return Response.json({ error: { code: "other_site", message: "This request came from another website, so it was stopped." } }, { status: 403 });
  }

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }
  headers.set("x-forwarded-for", clientIp(req, process.env));
  if (SECRET) headers.set("x-internal-secret", SECRET);

  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  const limit = BODY_LIMITS[path[0]] ?? DEFAULT_BODY_LIMIT;
  if (hasBody && Number(req.headers.get("content-length") || 0) > limit) return tooLarge(limit);
  // Raw bytes: Stripe signatures are computed over the exact body.
  const body = hasBody ? await req.arrayBuffer() : undefined;
  if (body && body.byteLength > limit) return tooLarge(limit);
  const deadline = Date.now() + RESTART_GRACE_MS;
  let upstream: Response;
  for (;;) {
    try {
      upstream = await fetch(`${ENGINE_URL}/${path.join("/")}${req.nextUrl.search}`, {
        method: req.method,
        headers,
        body,
        redirect: "manual",
        cache: "no-store",
        signal: req.signal,
      });
      break;
    } catch (err) {
      // A refused connection never reached the engine, so retrying is safe even for POST:
      // it happens for a few seconds while the engine restarts (code reload or deploy).
      if (req.signal.aborted || !connectionRefused(err) || Date.now() > deadline) return offline();
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  }

  const out = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  for (const cookie of upstream.headers.getSetCookie()) out.append("set-cookie", cookie);
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export { proxy as DELETE, proxy as GET, proxy as PATCH, proxy as POST, proxy as PUT };
