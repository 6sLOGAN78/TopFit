/** The theme is a device setting, not account data, so account deletion leaves it. */
export type Theme = "system" | "light" | "dark";

export const THEME_KEY = "rk-theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

/**
 * Runs in <head> before the first paint. Static text: never interpolate data into it,
 * because it carries the CSP nonce.
 */
export const THEME_SCRIPT = `(function(){var t;try{t=localStorage.getItem("rk-theme")}catch(e){}if(t!=="light"&&t!=="dark"){t=window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}document.documentElement.setAttribute("data-theme",t)})()`;

const listeners = new Set<() => void>();
// Holds the choice for this tab when storage refuses the write.
let unsaved: Theme | null = null;

export function readTheme(): Theme {
  if (unsaved) return unsaved;
  try {
    const stored = localStorage.getItem(THEME_KEY);
    return stored === "light" || stored === "dark" ? stored : "system";
  } catch {
    return "system";
  }
}

export function writeTheme(theme: Theme) {
  try {
    localStorage.setItem(THEME_KEY, theme);
    unsaved = null;
  } catch {
    unsaved = theme;
  }
  listeners.forEach((listener) => listener());
}

/** Changes made here and in other tabs. */
export function subscribeTheme(onChange: () => void) {
  function onStorage(event: StorageEvent) {
    // A null key means another tab cleared storage.
    if (event.key !== THEME_KEY && event.key !== null) return;
    unsaved = null;
    onChange();
  }
  listeners.add(onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(onChange);
    window.removeEventListener("storage", onStorage);
  };
}

/** Set data-theme from the choice, and keep it right when the OS or the choice changes. */
export function followTheme() {
  const media = window.matchMedia(DARK_QUERY);
  function apply() {
    const theme = readTheme();
    document.documentElement.dataset.theme =
      theme === "system" ? (media.matches ? "dark" : "light") : theme;
  }
  apply();
  media.addEventListener("change", apply);
  const unsubscribe = subscribeTheme(apply);
  return () => {
    media.removeEventListener("change", apply);
    unsubscribe();
  };
}
