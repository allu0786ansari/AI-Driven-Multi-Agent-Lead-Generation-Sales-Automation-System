/** Week 13: what people see when something goes wrong - a page that doesn't exist, a crash in the
 * dashboard, or no internet. */
import { WifiOff } from "lucide-react";
import { Component, useEffect, useState, type ErrorInfo, type ReactNode } from "react";
import { Link } from "react-router-dom";

export function NotFound() {
  return (
    <main className="flex min-h-full flex-col items-center justify-center gap-3 px-5 py-16 text-center">
      <p className="wide text-5xl font-black text-ink-3">404</p>
      <h1 className="text-xl font-bold">This page doesn't exist</h1>
      <p className="max-w-sm text-ink-2">The link may be old or mistyped.</p>
      <Link to="/leads" className="mt-2 rounded-md bg-ink px-4 py-2 text-sm font-semibold text-sheet">
        Go to leads
      </Link>
    </main>
  );
}

/** Catches a crash anywhere below it, so one broken screen doesn't leave a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("dashboard crashed", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <main role="alert" className="flex min-h-full flex-col items-center justify-center gap-3 px-5 py-16 text-center">
        <h1 className="text-xl font-bold">Something went wrong on this screen</h1>
        <p className="max-w-sm text-ink-2">
          Nothing you saved is lost. Reload to carry on; if it happens again, tell your admin what you were doing.
        </p>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="mt-2 rounded-md bg-ink px-4 py-2 text-sm font-semibold text-sheet"
        >
          Reload
        </button>
      </main>
    );
  }
}

/** A banner while the device has no connection; the dashboard reloads data when it is back. */
export function OfflineBanner() {
  const [online, setOnline] = useState(() => (typeof navigator === "undefined" ? true : navigator.onLine));
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  if (online) return null;
  return (
    <div role="status" className="fixed inset-x-0 top-0 z-50 flex items-center justify-center gap-2 bg-ink px-4 py-2 text-sm text-sheet">
      <WifiOff className="size-4" aria-hidden />
      No internet connection. Changes will need it; the page updates when it is back.
    </div>
  );
}
