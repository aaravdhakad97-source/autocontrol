/** Where to go after signing in: a page of this site, never another one. The engine checks the same way (safe_next). */
export function safeNext(raw: string | null | undefined): string {
  // Browsers drop tabs and line breaks and read "\\" as "/", so "/<tab>/other.site" would leave this site.
  return raw && raw.length <= 300 && /^\/(?!\/)[^\\\s\x00-\x1f\x7f]*$/.test(raw) ? raw : "/chat";
}
