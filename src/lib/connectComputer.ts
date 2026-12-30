"use client";
/**
 * The one permission for this computer: Lumisk opens an Allow / Deny window on the computer's own screen
 * (shown by Lumisk Link), and Allow there connects it with full access. Only someone at the computer can answer.
 */
import { useEffect } from "react";
import { api } from "./api";
import { toast } from "./toast";

const LOCAL_ORIGIN = /^http:\/\/(localhost|127\.0\.0\.1|\[::1\]):\d{2,5}$/;
const ASKED_KEY = "lumisk-asked-computer";

export type ConnectStatus = "asking" | "starting" | "connected" | "quiet";

/** Open the Allow / Deny window on this computer. `auto`: asked because Lumisk was opened, not by a click. */
export async function askToUseThisComputer(auto = false): Promise<ConnectStatus> {
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const res = await api<{ status: ConnectStatus }>("/devices/connect-here", {
    method: "POST",
    json: { server: LOCAL_ORIGIN.test(origin) ? origin : null, auto },
  });
  return res.status;
}

/** When Lumisk is opened and this computer isn't connected yet, ask once (per browser tab) on the screen. */
export function useAskForComputerOnOpen(signedInMember: boolean) {
  useEffect(() => {
    if (!signedInMember) return;
    try {
      if (sessionStorage.getItem(ASKED_KEY)) return;
      sessionStorage.setItem(ASKED_KEY, "1");
    } catch {
      /* private mode: ask anyway */
    }
    askToUseThisComputer(true)
      .then((status) => {
        if (status === "asking") toast("Lumisk is asking on your screen: press Allow to let it use this computer.", "info", 8000);
      })
      .catch(() => {
        /* not available here (a hosted Lumisk, no Node.js...): nothing to ask */
      });
  }, [signedInMember]);
}
