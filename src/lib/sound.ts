"use client";
/** Tiny optional robot sounds (Web Audio, no files). OFF by default; toggled in Settings. */
const KEY = "robot-sounds";

export function soundsEnabled(): boolean {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

export function setSoundsEnabled(on: boolean) {
  try {
    localStorage.setItem(KEY, on ? "on" : "off");
  } catch {
    /* ignore */
  }
}

let ctx: AudioContext | null = null;

export function chime(kind: "done" | "error" | "switch") {
  if (!soundsEnabled()) return;
  try {
    ctx ??= new AudioContext();
    const notes = kind === "done" ? [660, 880] : kind === "switch" ? [520, 520] : [330, 220];
    notes.forEach((freq, i) => {
      const osc = ctx!.createOscillator();
      const gain = ctx!.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const start = ctx!.currentTime + i * 0.11;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(0.06, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.18);
      osc.connect(gain).connect(ctx!.destination);
      osc.start(start);
      osc.stop(start + 0.2);
    });
  } catch {
    /* audio unavailable */
  }
}
