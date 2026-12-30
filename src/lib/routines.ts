/** Scheduled tasks: things Lumisk does by itself at set times. */
import { api } from "./api";

export type Every = "once" | "hour" | "day" | "weekday" | "week";

export interface Routine {
  id: string;
  name: string;
  prompt: string;
  /** In words: "every weekday at 09:00". */
  when: string;
  every: Every;
  at: string;
  /** 0 = Monday (for "week"). */
  day: number;
  date: string;
  tz: string;
  enabled: boolean;
  next_run: string | null;
  last_run: string | null;
  last_status: string;
  conversation_id: string | null;
}

export type RoutineBody = Pick<Routine, "name" | "prompt" | "every" | "at" | "day" | "date" | "tz">;

const path = (id: string) => `/routines/${encodeURIComponent(id)}`;

export const loadRoutines = () => api<{ routines: Routine[] }>("/routines");
export const addRoutine = (body: RoutineBody) => api<{ routine: Routine }>("/routines", { json: body });
export const changeRoutine = (id: string, body: RoutineBody) => api<{ routine: Routine }>(path(id), { method: "PUT", json: body });
export const switchRoutine = (id: string, enabled: boolean) => api<{ routine: Routine }>(path(id), { method: "PATCH", json: { enabled } });
export const runRoutine = (id: string) => api<{ routine: Routine }>(`${path(id)}/run`, { method: "POST" });
export const deleteRoutine = (id: string) => api<{ ok: boolean }>(path(id), { method: "DELETE" });
