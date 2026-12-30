"use client";
/** Light / dark / system theme, saved in the browser. The default is light (warm ivory). */
import { useEffect, useState } from "react";
import { THEME_KEY as KEY } from "./theme-script";

export type ThemeChoice = "light" | "dark" | "system";

function resolve(choice: ThemeChoice): "light" | "dark" {
  if (choice !== "system") return choice;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function readTheme(): ThemeChoice {
  try {
    const value = localStorage.getItem(KEY);
    return value === "dark" || value === "system" ? value : "light";
  } catch {
    return "light";
  }
}

export function applyTheme(choice: ThemeChoice): void {
  try {
    localStorage.setItem(KEY, choice);
  } catch {
    /* private mode: still switch for this visit */
  }
  document.documentElement.dataset.theme = resolve(choice);
  window.dispatchEvent(new CustomEvent("lumisk-theme", { detail: choice }));
}

export function useTheme(): [ThemeChoice, (choice: ThemeChoice) => void] {
  const [choice, setChoice] = useState<ThemeChoice>("light");
  useEffect(() => {
    setChoice(readTheme());
    const onChange = (e: Event) => setChoice((e as CustomEvent<ThemeChoice>).detail);
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystem = () => readTheme() === "system" && applyTheme("system");
    window.addEventListener("lumisk-theme", onChange);
    media.addEventListener("change", onSystem);
    return () => {
      window.removeEventListener("lumisk-theme", onChange);
      media.removeEventListener("change", onSystem);
    };
  }, []);
  return [choice, applyTheme];
}
