/** Email-confirmation helpers shared by sign-up, the chat banner and the /verify page. */

export interface VerificationResult {
  sent: boolean;
  /** Development only, when no email service is set up: the link itself. Never sent in production. */
  dev_url: string | null;
  already_verified?: boolean;
}

const KEY = "lumisk:dev-verify-url";

export function rememberDevLink(url: string | null) {
  try {
    if (url) sessionStorage.setItem(KEY, url);
    else sessionStorage.removeItem(KEY);
  } catch {
    /* storage blocked */
  }
}

export function readDevLink(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

/** Same-origin path of a dev link, so it opens in this tab without leaving the site. */
export function devLinkPath(url: string): string {
  try {
    const parsed = new URL(url, window.location.origin);
    return parsed.pathname + parsed.search;
  } catch {
    return url;
  }
}
