"use client";
/** Tiny global store for the signed-in user (useSyncExternalStore, no extra dependency). */
import { useSyncExternalStore } from "react";
import { api } from "./api";
import type { User } from "./types";

interface SessionState {
  user: User | null;
  loaded: boolean;
  dailyBonus: number | null;
}

let state: SessionState = { user: null, loaded: false, dailyBonus: null };
const SERVER_STATE: SessionState = state;
const listeners = new Set<() => void>();

function set(partial: Partial<SessionState>) {
  state = { ...state, ...partial };
  listeners.forEach((listener) => listener());
}

export const sessionStore = {
  get: () => state,
  set,
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

export function useSession(): SessionState {
  return useSyncExternalStore(sessionStore.subscribe, sessionStore.get, () => SERVER_STATE);
}

let inflight: Promise<User | null> | null = null;

export function refreshSession(): Promise<User | null> {
  inflight ??= api<{ user: User | null; daily_bonus: number | null }>("/auth/me")
    .then((data) => {
      set({ user: data.user, loaded: true, dailyBonus: data.daily_bonus ?? null });
      return data.user;
    })
    .catch(() => {
      set({ loaded: true });
      return state.user;
    })
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Apply balance/trial numbers from a finished stream without another round trip. */
export function applyBalance(balance?: number | null, trialRemaining?: number | null) {
  if (!state.user) return;
  const user = { ...state.user };
  if (typeof balance === "number") user.credits = balance;
  if (typeof trialRemaining === "number") user.trial_remaining = trialRemaining;
  set({ user });
}

export async function logout() {
  await api("/auth/logout", { method: "POST" }).catch(() => undefined);
  set({ user: null, loaded: true });
}
