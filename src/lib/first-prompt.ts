/**
 * Carries a message typed on the landing page into the chat. It travels in this tab's session storage,
 * never in the address, so it doesn't end up in history, logs or a shared link.
 */
const KEY = "lumisk-first-prompt";
const MAX_AGE_MS = 10 * 60_000;

export function keepFirstPrompt(text: string): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ text: text.slice(0, 8_000), at: Date.now() }));
  } catch {
    /* storage is off: the chat simply opens empty */
  }
}

/** Reads the message once; a second call (or an old one) gives nothing. */
export function takeFirstPrompt(): string | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    sessionStorage.removeItem(KEY);
    const { text, at } = JSON.parse(raw) as { text?: unknown; at?: unknown };
    if (typeof text !== "string" || typeof at !== "number" || Date.now() - at > MAX_AGE_MS) return null;
    return text.trim() || null;
  } catch {
    return null;
  }
}
