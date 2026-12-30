import { useEffect, useRef } from "react";

/** Repeat something while the tab is on screen. Hidden tabs rest, and catch up once when they come back. */
export function useWhileVisible(work: () => void, everyMs: number, on = true): void {
  const latest = useRef(work);
  useEffect(() => {
    latest.current = work;
  });
  useEffect(() => {
    if (!on) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) latest.current();
    }, everyMs);
    const back = () => {
      if (!document.hidden) latest.current();
    };
    document.addEventListener("visibilitychange", back);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, [everyMs, on]);
}
