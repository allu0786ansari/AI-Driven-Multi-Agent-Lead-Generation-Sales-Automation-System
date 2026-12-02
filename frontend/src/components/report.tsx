import type { ReactNode } from "react";

/** Building blocks shared by Analytics, My performance and Team performance. */

export const PERIODS = [7, 30, 90] as const;
export type Period = (typeof PERIODS)[number];

export function PeriodPicker({ days, onChange }: { days: Period; onChange: (d: Period) => void }) {
  return (
    <div role="radiogroup" aria-label="Period" className="flex rounded-md border border-rule bg-sheet p-0.5">
      {PERIODS.map((d) => (
        <button
          key={d}
          type="button"
          role="radio"
          aria-checked={d === days}
          onClick={() => onChange(d)}
          className={`rounded px-3 py-1.5 text-sm font-medium ${d === days ? "bg-ink text-sheet" : "text-ink-2 hover:text-ink"}`}
        >
          {d} days
        </button>
      ))}
    </div>
  );
}

export function Tile({ label, value, sub }: { label: string; value: string; sub?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 bg-sheet px-5 py-4">
      <span className="text-sm text-ink-2">{label}</span>
      <span className="wide text-[28px] leading-none font-extrabold text-ink">{value}</span>
      {sub && <span className="text-xs text-ink-3">{sub}</span>}
    </div>
  );
}

export function Card({ title, intro, children }: { title: string; intro?: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-4 bg-sheet px-5 py-5 md:px-6">
      <div>
        <h2 className="text-[17px] font-semibold">{title}</h2>
        {intro && <p className="mt-0.5 text-sm text-ink-2">{intro}</p>}
      </div>
      {children}
    </section>
  );
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="flex flex-col gap-1.5 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-4 border-b border-rule pb-1.5 last:border-0">
          <dt className="text-ink-2">{k}</dt>
          <dd className="tabular text-right text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}
