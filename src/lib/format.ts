export function cn(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

export function formatMs(ms?: number | null): string {
  if (ms == null) return "";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)}s`;
}

export function formatCredits(value: number): string {
  return new Intl.NumberFormat("en-US").format(value);
}

/** `amount` is in the smallest unit: cents or paise. */
export function formatPrice(amount: number, currency: "usd" | "inr" = "usd"): string {
  const digits = amount % 100 ? 2 : 0;
  return new Intl.NumberFormat(currency === "inr" ? "en-IN" : "en-US", {
    style: "currency", currency: currency.toUpperCase(), minimumFractionDigits: digits, maximumFractionDigits: digits,
  }).format(amount / 100);
}

export function timeAgo(iso?: string | null): string {
  if (!iso) return "";
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  const minutes = seconds / 60;
  if (minutes < 60) return `${Math.floor(minutes)}m ago`;
  const hours = minutes / 60;
  if (hours < 24) return `${Math.floor(hours)}h ago`;
  const days = hours / 24;
  if (days < 7) return `${Math.floor(days)}d ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function pct(value: number, digits = 0): string {
  return `${(value * 100).toFixed(digits)}%`;
}

export const ROLE_LABEL: Record<string, string> = {
  planner: "Planner",
  copywriter: "Copywriter",
  designer: "Designer",
  coder: "Coder",
  reviewer: "Reviewer",
  editor: "Editor",
  drafter: "Drafter",
  synthesizer: "Lead",
  compare: "Model",
  verifier: "Checker",
  image: "Artist",
};
