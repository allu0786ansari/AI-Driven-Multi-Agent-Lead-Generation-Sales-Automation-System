// Week 14: the dashboard reports its own errors and how fast pages load (D-079, D-080).
//
// Errors: uncaught errors, unhandled promise rejections and crashes caught by the error
// boundary go to POST /api/client-errors, where they are grouped with the server's errors
// (Settings -> Errors). The same error is sent once per page load, at most 20 per load.
//
// Speed: Largest Contentful Paint, Interaction to Next Paint (the slowest interaction),
// Cumulative Layout Shift, First Contentful Paint and Time to First Byte, measured with the
// browser's PerformanceObserver and sent once, when the page is hidden (navigator.sendBeacon).
// No personal data: the page path with IDs replaced, and the numbers.
import { getToken } from "./api";

const MAX_REPORTS = 20;
const sent = new Set<string>();
let installed = false;

/** "/leads/3f2a..." -> "/leads/:id" */
export function pagePath(path: string = window.location.pathname): string {
  return path.replace(/\/[0-9a-f]{8}-[0-9a-f-]{27,}|\/[0-9a-f]{16,}|\/\d+/gi, "/:id");
}

export function reportError(error: unknown, componentStack = ""): void {
  try {
    const err = error instanceof Error ? error : new Error(String(error));
    const key = `${err.name}:${err.message}`;
    if (sent.has(key) || sent.size >= MAX_REPORTS) return;
    sent.add(key);
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    void fetch("/api/client-errors", {
      method: "POST",
      headers,
      keepalive: true,
      body: JSON.stringify({
        kind: err.name || "Error",
        message: (err.message || String(error)).slice(0, 2000),
        stack: (err.stack ?? "").slice(0, 10000),
        component_stack: componentStack.slice(0, 5000),
        page: pagePath(),
      }),
    }).catch(() => undefined);
  } catch {
    /* reporting must never cause an error of its own */
  }
}

type Vitals = Partial<Record<"LCP" | "INP" | "CLS" | "FCP" | "TTFB", number>>;

function observe(type: string, onEntry: (e: PerformanceEntry) => void, extra: Record<string, unknown> = {}): void {
  try {
    if (!PerformanceObserver.supportedEntryTypes?.includes(type)) return;
    new PerformanceObserver((list) => list.getEntries().forEach(onEntry)).observe({ type, buffered: true, ...extra });
  } catch {
    /* an older browser: that measure is skipped */
  }
}

export function installMonitoring(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  window.addEventListener("error", (e) => {
    if (e.error || e.message) reportError(e.error ?? new Error(e.message));
  });
  window.addEventListener("unhandledrejection", (e) => reportError(e.reason));

  const vitals: Vitals = {};
  const page = pagePath();
  observe("largest-contentful-paint", (e) => (vitals.LCP = e.startTime));
  observe("paint", (e) => {
    if (e.name === "first-contentful-paint") vitals.FCP = e.startTime;
  });
  let cls = 0;
  observe("layout-shift", (e) => {
    const shift = e as PerformanceEntry & { value: number; hadRecentInput: boolean };
    if (!shift.hadRecentInput) vitals.CLS = cls += shift.value;
  });
  observe(
    "event",
    (e) => {
      const ev = e as PerformanceEntry & { interactionId?: number };
      if (ev.interactionId) vitals.INP = Math.max(vitals.INP ?? 0, e.duration);
    },
    { durationThreshold: 40 },
  );
  try {
    const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
    if (nav) vitals.TTFB = Math.max(0, nav.responseStart - nav.startTime);
  } catch {
    /* no navigation timing */
  }

  let flushed = false;
  const flush = () => {
    if (flushed || Object.keys(vitals).length === 0) return;
    flushed = true;
    const body = JSON.stringify({ page, vitals });
    try {
      if (!navigator.sendBeacon?.("/api/client-metrics", new Blob([body], { type: "application/json" }))) {
        void fetch("/api/client-metrics", { method: "POST", body, keepalive: true, headers: { "Content-Type": "application/json" } });
      }
    } catch {
      /* the numbers are a nicety */
    }
  };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flush();
  });
  window.addEventListener("pagehide", flush);
}
