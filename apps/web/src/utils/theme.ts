/** Theme handling: light / dark, persisted in localStorage, applied via data-theme on <html>. */
export type Theme = "light" | "dark";
export const THEME_STORAGE_KEY = "ecl.theme";

export interface ThemeStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

function defaultStore(): ThemeStore | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function systemTheme(): Theme {
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  return "dark";
}

export function storedTheme(store: ThemeStore | null = defaultStore()): Theme | null {
  try {
    const v = store?.getItem(THEME_STORAGE_KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

/** The saved choice if there is one, otherwise the operating-system preference. */
export function resolveTheme(store: ThemeStore | null = defaultStore(), system: () => Theme = systemTheme): Theme {
  return storedTheme(store) ?? system();
}

export function applyTheme(theme: Theme, root: { setAttribute(name: string, value: string): void } = document.documentElement): void {
  root.setAttribute("data-theme", theme);
}

export function persistTheme(theme: Theme, store: ThemeStore | null = defaultStore()): void {
  try {
    store?.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // storage unavailable (private mode): the theme still applies for this visit
  }
}

export function nextTheme(theme: Theme): Theme {
  return theme === "dark" ? "light" : "dark";
}

/** Colour token reference for SVG attributes and inline styles, e.g. tok("diag-conflict"). */
export function tok(name: string, alpha?: number): string {
  return alpha === undefined ? `rgb(var(--c-${name}))` : `rgb(var(--c-${name}) / ${alpha})`;
}
