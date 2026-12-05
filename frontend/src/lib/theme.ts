// Week 14 (D-076): light, dark, or the device's own setting. The choice is saved on the
// account (it follows the person to every device) and remembered here for the first paint.

export type Theme = "system" | "light" | "dark";
const KEY = "leaddesk.theme";

export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  else delete root.dataset.theme;
  try {
    if (theme === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    /* storage unavailable: the account still has it */
  }
}

/** Before React renders: the theme from last time, so the page doesn't flash. */
export function applySavedTheme(): void {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
  } catch {
    /* nothing saved */
  }
}
