"use client";
import { useCallback, useEffect, useRef, useState } from "react";

/** True after `ms` without pointer, key, scroll or touch activity. */
export function useIdle(ms = 20_000): boolean {
  const [idle, setIdle] = useState(false);
  useEffect(() => {
    let timer = window.setTimeout(() => setIdle(true), ms);
    const wake = () => {
      setIdle(false);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setIdle(true), ms);
    };
    const events = ["pointermove", "pointerdown", "keydown", "scroll", "touchstart"] as const;
    events.forEach((name) => window.addEventListener(name, wake, { passive: true }));
    return () => {
      window.clearTimeout(timer);
      events.forEach((name) => window.removeEventListener(name, wake));
    };
  }, [ms]);
  return idle;
}

const KONAMI = ["ArrowUp", "ArrowUp", "ArrowDown", "ArrowDown", "ArrowLeft", "ArrowRight", "ArrowLeft", "ArrowRight", "b", "a"];

/** Calls `onCode` when the Konami code is typed (an easter egg: the robot dances). */
export function useKonami(onCode: () => void) {
  const saved = useRef(onCode);
  saved.current = onCode;
  useEffect(() => {
    let index = 0;
    const onKey = (event: KeyboardEvent) => {
      const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
      index = key === KONAMI[index] ? index + 1 : key === KONAMI[0] ? 1 : 0;
      if (index === KONAMI.length) {
        index = 0;
        saved.current();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

/** Play a transient state (jump, spin, success…) for `ms`, then fall back to the base state. */
export function useTransientState<T extends string>(base: T) {
  const [transient, setTransient] = useState<{ state: T; nonce: number } | null>(null);
  const timer = useRef(0);
  const counter = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  // Stable identity, so it's safe to call from effects and stream callbacks.
  const play = useCallback((state: T, ms = 900) => {
    window.clearTimeout(timer.current);
    counter.current += 1;
    setTransient({ state, nonce: counter.current });
    timer.current = window.setTimeout(() => setTransient(null), ms);
  }, []);
  return { state: transient?.state ?? base, nonce: transient?.nonce ?? 0, play };
}
