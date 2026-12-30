/** Who is asking, and from which site. Used by the proxy in front of the engine. */
type Asked = { method: string; headers: Headers };
type Env = Record<string, string | undefined>;

/** scripts/dev.mjs and fast.mjs start Lumisk so that only this computer can open it. */
const onlyHere = (env: Env) => env.LUMISK_ONLY_HERE === "1";

/**
 * The visitor's address, for the limits per network. Any visitor can write these headers themselves, so they count only
 * when something in front of Lumisk sets them: Vercel, or your own proxy (TRUST_PROXY=1). Otherwise everyone shares one
 * address, and so one limit.
 */
export function clientIp(req: Asked, env: Env): string {
  if (onlyHere(env)) return "127.0.0.1";
  const real = req.headers.get("x-real-ip")?.trim();
  if (env.VERCEL && real) return real;
  if (env.VERCEL || env.TRUST_PROXY === "1" || env.TRUST_PROXY === "true") {
    // The hop closest to us: earlier entries can be written by the visitor.
    const hops = (req.headers.get("x-forwarded-for") || "").split(",").map((part) => part.trim()).filter(Boolean);
    return hops.at(-1) || real || "network";
  }
  return "network";
}

const LOCAL_NAME = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i;

/** True when another website is behind this request, so it must not change anything here. */
export function crossSite(req: Asked, env: Env): boolean {
  const host = (req.headers.get("host") || "").toLowerCase();
  // Another site can point its own name at this computer; then its pages would count as this site.
  if (onlyHere(env) && !LOCAL_NAME.test(host)) return true;
  if (req.method === "GET" || req.method === "HEAD") return false;
  const origin = req.headers.get("origin");
  if (origin === null) {
    // Programs (the Lumisk app, Lumisk Link, Stripe) send neither header; browsers always send at least one.
    const from = req.headers.get("sec-fetch-site");
    return from !== null && from !== "same-origin" && from !== "none";
  }
  try {
    const asking = new URL(origin).host;
    return asking !== host && asking !== new URL(env.PUBLIC_URL || "http://localhost:3000").host;
  } catch {
    return true; // "null": a sandboxed page
  }
}
