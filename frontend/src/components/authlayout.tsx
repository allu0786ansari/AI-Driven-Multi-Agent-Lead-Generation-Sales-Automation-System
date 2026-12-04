import type { ReactNode } from "react";
import { Link } from "react-router-dom";

/** The frame of the pages people see signed out: sign in, forgot password, invitation (Week 13). */
export function AuthLayout({ title, intro, children }: { title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <main className="flex min-h-full items-center justify-center px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-end gap-1.5" aria-hidden>
          <span className="h-7 w-3 rounded-sm bg-cold" />
          <span className="h-10 w-3 rounded-sm bg-warm" />
          <span className="h-14 w-3 rounded-sm bg-hot" />
        </div>
        <h1 className="wide text-3xl font-black">{title}</h1>
        {intro ? <div className="mt-2 text-ink-2">{intro}</div> : null}
        {children}
        <footer className="mt-10 flex gap-4 text-xs text-ink-3">
          <Link to="/privacy" className="underline">
            Privacy notice
          </Link>
          <span>Lead desk</span>
        </footer>
      </div>
    </main>
  );
}

/** A short success or information line (green), announced to screen readers. */
export function Notice({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="rounded-md border border-cold/30 bg-cold/5 px-3 py-2 text-sm text-ink">
      {children}
    </p>
  );
}
