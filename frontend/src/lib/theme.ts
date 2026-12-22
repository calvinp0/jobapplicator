import { useCallback, useEffect, useState } from "react";

/**
 * Light / dark / follow-the-system theme. The choice lives in localStorage;
 * the resolved theme is written to ``<html data-theme>`` so the CSS tokens
 * in styles.css switch. index.html applies the stored choice before React
 * loads, so the page does not flash light on a dark setting.
 */
export type ThemeChoice = "light" | "dark" | "system";

const STORAGE_KEY = "jobapply.theme";

function systemPrefersDark(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches
  );
}

export function readThemeChoice(): ThemeChoice {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    if (value === "light" || value === "dark" || value === "system") {
      return value;
    }
  } catch {
    // Storage can be unavailable (private mode, tests); fall through.
  }
  return "system";
}

export function applyTheme(choice: ThemeChoice): void {
  const dark = choice === "dark" || (choice === "system" && systemPrefersDark());
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  // The strip around a phone's clock takes the page's own colour (--paper).
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", dark ? "#121614" : "#eef0ea");
}

const NEXT: Record<ThemeChoice, ThemeChoice> = {
  system: "light",
  light: "dark",
  dark: "system",
};

export function useTheme(): {
  choice: ThemeChoice;
  cycle: () => void;
} {
  const [choice, setChoice] = useState<ThemeChoice>(() => readThemeChoice());

  useEffect(() => {
    applyTheme(choice);
    try {
      window.localStorage.setItem(STORAGE_KEY, choice);
    } catch {
      // Ignore: the theme still applies for this session.
    }
    if (choice !== "system" || typeof window.matchMedia !== "function") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applyTheme("system");
    media.addEventListener?.("change", onChange);
    return () => media.removeEventListener?.("change", onChange);
  }, [choice]);

  const cycle = useCallback(() => setChoice((c) => NEXT[c]), []);
  return { choice, cycle };
}
