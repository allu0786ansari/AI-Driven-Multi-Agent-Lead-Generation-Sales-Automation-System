/** Week 14: Settings -> Errors (D-079), Performance (D-080) and Export data (D-077). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Download } from "lucide-react";
import { useState } from "react";
import { ColumnChart } from "../components/charts";
import { Tile } from "../components/report";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, ScrollX, Select, Spinner } from "../components/ui";
import { api, download } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime, shortTime } from "../lib/format";
import { Block } from "./Settings";

// ------------------------------------------------------------------ errors

export interface ErrorGroup {
  group_id: string;
  source: "server" | "worker" | "browser";
  kind: string;
  message: string;
  location: string;
  status: "open" | "resolved" | "ignored";
  count: number;
  users_affected: number;
  first_seen_at: string;
  last_seen_at: string;
  first_release: string;
  last_release: string;
  resolved_at: string | null;
  resolved_by: string | null;
  regressed_at: string | null;
}

interface ErrorDetail extends ErrorGroup {
  events: { at: string; trace_id: string; user_id: string | null; user_name: string | null; release: string; where: string; device: string; detail: string }[];
}

const SOURCE_LABEL: Record<ErrorGroup["source"], string> = {
  server: "Server",
  worker: "Background work",
  browser: "Dashboard (browser)",
};
const STATUS_TABS = [
  ["open", "Open"],
  ["resolved", "Resolved"],
  ["ignored", "Ignored"],
  ["all", "All"],
] as const;

function ErrorRow({ g, canChange }: { g: ErrorGroup; canChange: boolean }) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const toast = useToast();
  const detail = useQuery({
    queryKey: ["error", g.group_id],
    queryFn: () => api<ErrorDetail>(`/api/system/errors/${g.group_id}`),
    enabled: open,
  });
  const change = useMutation({
    mutationFn: (status: ErrorGroup["status"]) => api<ErrorGroup>(`/api/system/errors/${g.group_id}`, { method: "PATCH", json: { status } }),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ["errors"] });
      toast.show(d.status === "resolved" ? "Marked resolved. You'll be told if it happens again." : d.status === "ignored" ? "Ignored: counted, never alerted." : "Reopened.");
    },
  });
  return (
    <li className="border-b border-rule last:border-0" data-error={g.group_id}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="grid w-full grid-cols-[1rem_1fr] items-start gap-2 px-3 py-3 text-left hover:bg-sheet-2"
      >
        {open ? <ChevronDown className="mt-0.5 size-4 text-ink-3" aria-hidden /> : <ChevronRight className="mt-0.5 size-4 text-ink-3" aria-hidden />}
        <span className="min-w-0">
          <span className="flex flex-wrap items-baseline gap-x-2">
            <span className="font-semibold">{g.kind}</span>
            <span className="text-xs text-ink-3">{SOURCE_LABEL[g.source]}</span>
            {g.regressed_at && g.status === "open" && <span className="text-xs font-semibold text-hot-text">Came back</span>}
          </span>
          <span className="mt-0.5 block break-words text-sm text-ink-2">{g.message}</span>
          <span className="tabular mt-1 block text-xs text-ink-3">
            {g.count} time{g.count === 1 ? "" : "s"} · {g.users_affected} {g.users_affected === 1 ? "person" : "people"} · last{" "}
            {shortTime(g.last_seen_at)} · first {shortTime(g.first_seen_at)}
          </span>
        </span>
      </button>
      {open && (
        <div className="flex flex-col gap-3 px-3 pb-4 pl-9">
          {g.location && (
            <p className="text-sm">
              <span className="text-ink-3">Where: </span>
              <code className="break-all">{g.location}</code>
            </p>
          )}
          <p className="text-sm text-ink-3">
            Versions {g.first_release}
            {g.last_release !== g.first_release ? ` to ${g.last_release}` : ""}
            {g.resolved_at ? ` · resolved by ${g.resolved_by} on ${dateTime(g.resolved_at)}` : ""}
          </p>
          {canChange && (
            <div className="flex flex-wrap gap-2">
              {g.status !== "resolved" && (
                <Button busy={change.isPending} onClick={() => change.mutate("resolved")}>
                  Mark resolved
                </Button>
              )}
              {g.status !== "ignored" && (
                <Button busy={change.isPending} onClick={() => change.mutate("ignored")}>
                  Ignore
                </Button>
              )}
              {g.status !== "open" && (
                <Button busy={change.isPending} onClick={() => change.mutate("open")}>
                  Reopen
                </Button>
              )}
            </div>
          )}
          {change.isError && <ErrorNote error={change.error} />}
          {detail.isPending ? (
            <Spinner label="Loading the occurrences" />
          ) : detail.isError ? (
            <ErrorNote error={detail.error} />
          ) : (
            <div>
              <h4 className="text-sm font-semibold">Newest occurrences</h4>
              <ul className="mt-2 flex flex-col gap-2">
                {detail.data.events.slice(0, 10).map((e, i) => (
                  <li key={i} className="min-w-0 rounded-md bg-sheet-2 px-3 py-2 text-sm">
                    <p className="tabular text-xs text-ink-3">
                      {dateTime(e.at)}
                      {e.where && ` · ${e.where}`}
                      {e.user_name && ` · ${e.user_name}`}
                      {e.device && ` · ${e.device}`}
                      {e.trace_id && ` · trace ${e.trace_id}`}
                    </p>
                    {e.detail && (
                      <details className="mt-1">
                        <summary className="cursor-pointer text-xs text-ink-2">Details</summary>
                        <ScrollX label="Error details" className="mt-1 max-h-72 overflow-y-auto rounded bg-sheet p-2">
                          <pre className="text-xs leading-relaxed whitespace-pre">{e.detail}</pre>
                        </ScrollX>
                      </details>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

export function Errors() {
  const { can } = useAuth();
  const [status, setStatus] = useState<(typeof STATUS_TABS)[number][0]>("open");
  const [source, setSource] = useState("all");
  const q = useQuery({
    queryKey: ["errors", status, source],
    queryFn: () =>
      api<{ groups: ErrorGroup[]; counts: Record<string, number>; last_24h: number }>(`/api/system/errors?status=${status}&source=${source}`),
    refetchInterval: 30000,
  });
  return (
    <Block
      title="Errors"
      intro="Every error from the server, the background work and people's dashboards, grouped by kind. A new kind, or a resolved one that comes back, alerts the admins. Mark one resolved when it is fixed; ignore what is not worth fixing."
    >
      <div className="flex flex-wrap items-center gap-3">
        <div role="radiogroup" aria-label="Status" className="flex rounded-md border border-rule bg-sheet p-0.5">
          {STATUS_TABS.map(([k, label]) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={status === k}
              onClick={() => setStatus(k)}
              className={`rounded px-3 py-1.5 text-sm font-medium ${status === k ? "bg-ink text-sheet" : "text-ink-2 hover:text-ink"}`}
            >
              {label}
              {k !== "all" && q.data ? ` (${q.data.counts[k] ?? 0})` : ""}
            </button>
          ))}
        </div>
        <Select aria-label="From" value={source} onChange={(e) => setSource(e.target.value)} className="h-9 w-auto text-sm">
          <option value="all">From anywhere</option>
          {Object.entries(SOURCE_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </Select>
        {q.data && <span className="text-sm text-ink-3">{q.data.last_24h} in the last 24 hours</span>}
      </div>
      <div className="mt-4">
        {q.isPending ? (
          <Spinner />
        ) : q.isError ? (
          <ErrorNote error={q.error} />
        ) : q.data.groups.length === 0 ? (
          <p className="text-sm text-ink-2">{status === "open" ? "No open errors." : "Nothing here."}</p>
        ) : (
          <ul aria-label="Errors" className="rounded-md border border-rule">
            {q.data.groups.map((g) => (
              <ErrorRow key={g.group_id} g={g} canChange={can("settings.manage")} />
            ))}
          </ul>
        )}
      </div>
    </Block>
  );
}

// ------------------------------------------------------------------ performance

interface Summary {
  count: number;
  errors: number;
  error_rate: number;
  mean: number | null;
  p50: number | null;
  p75: number | null;
  p95: number | null;
  p99: number | null;
  max: number;
}
interface Named extends Summary {
  name: string;
}
interface Vital {
  name: "LCP" | "INP" | "CLS" | "FCP" | "TTFB";
  count: number;
  p75: number | null;
  rating: "good" | "needs_improvement" | "poor" | "none";
  good: number;
  poor: number;
  worst_pages: { page: string; p75: number; count: number }[];
}
export interface PerfData {
  hours: number;
  slow_ms: number;
  http: Summary;
  series: { at: string; count: number; errors: number; p95: number | null }[];
  routes: Named[];
  jobs: Named[];
  model: Named[];
  vitals: Vital[];
  queue: { pending: number; oldest_waiting_seconds: number };
}

const RANGES = [
  [1, "Last hour"],
  [24, "24 hours"],
  [168, "7 days"],
  [720, "30 days"],
] as const;
const VITAL_LABEL: Record<Vital["name"], string> = {
  LCP: "Page shows its main content",
  INP: "Reacts to a click or key",
  CLS: "Layout jumps (score)",
  FCP: "First thing on screen",
  TTFB: "Server's first byte",
};
const RATING: Record<Vital["rating"], { text: string; color: string }> = {
  good: { text: "Good", color: "var(--ok-text)" },
  needs_improvement: { text: "Needs improvement", color: "var(--warm-text)" },
  poor: { text: "Poor", color: "var(--danger)" },
  none: { text: "No data yet", color: "var(--ink-3)" },
};

function ms(v: number | null | undefined): string {
  if (v == null) return "-";
  return v >= 1000 ? `${(v / 1000).toFixed(v >= 10000 ? 0 : 1)} s` : `${Math.round(v)} ms`;
}

function TimingTable({ rows, label, empty }: { rows: Named[]; label: string; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-ink-2">{empty}</p>;
  return (
    <ScrollX label={label}>
      <table className="w-full min-w-[520px] text-sm">
        <thead>
          <tr className="border-b border-rule text-left text-ink-2">
            <th className="py-1.5 font-medium">{label}</th>
            <th className="py-1.5 text-right font-medium">Count</th>
            <th className="py-1.5 text-right font-medium">Median</th>
            <th className="py-1.5 text-right font-medium">95%</th>
            <th className="py-1.5 text-right font-medium">Slowest</th>
            <th className="py-1.5 text-right font-medium">Failed</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className="border-b border-rule last:border-0">
              <td className="py-1.5 pr-3 break-all">
                <code className="text-xs">{r.name}</code>
              </td>
              <td className="tabular py-1.5 text-right">{r.count}</td>
              <td className="tabular py-1.5 text-right">{ms(r.p50)}</td>
              <td className="tabular py-1.5 text-right font-medium">{ms(r.p95)}</td>
              <td className="tabular py-1.5 text-right">{ms(r.max)}</td>
              <td className={`tabular py-1.5 text-right ${r.errors ? "text-danger" : ""}`}>{r.errors ? `${(r.error_rate * 100).toFixed(1)}%` : "0"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </ScrollX>
  );
}

export function PerformanceMonitor() {
  const [hours, setHours] = useState<number>(24);
  const q = useQuery({ queryKey: ["performance", hours], queryFn: () => api<PerfData>(`/api/system/performance?hours=${hours}`), refetchInterval: 30000 });
  const d = q.data;
  const stepLabel = (iso: string) =>
    hours <= 24 ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : new Date(iso).toLocaleDateString([], { day: "numeric", month: "short" });
  return (
    <Block
      title="Performance"
      intro="How fast the dashboard answers, how long the background work and the AI model take, and how quickly pages load on people's devices. Admins are alerted when answers stay slow or customers' messages wait in the queue."
    >
      <div role="radiogroup" aria-label="Period" className="flex w-fit rounded-md border border-rule bg-sheet p-0.5">
        {RANGES.map(([h, label]) => (
          <button
            key={h}
            type="button"
            role="radio"
            aria-checked={hours === h}
            onClick={() => setHours(h)}
            className={`rounded px-3 py-1.5 text-sm font-medium ${hours === h ? "bg-ink text-sheet" : "text-ink-2 hover:text-ink"}`}
          >
            {label}
          </button>
        ))}
      </div>
      {q.isPending ? (
        <Spinner />
      ) : q.isError ? (
        <div className="mt-4">
          <ErrorNote error={q.error} />
        </div>
      ) : (
        d && (
          <div className="mt-5 flex flex-col gap-8">
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-rule bg-rule sm:grid-cols-4">
              <Tile label="Requests" value={String(d.http.count)} sub={`${(d.http.error_rate * 100).toFixed(1)}% failed`} />
              <Tile label="Median answer" value={ms(d.http.p50)} />
              <Tile label="95% within" value={ms(d.http.p95)} sub={`alert above ${ms(d.slow_ms)}`} />
              <Tile label="Queue now" value={String(d.queue.pending)} sub={d.queue.pending ? `oldest ${Math.round(d.queue.oldest_waiting_seconds / 60)} min` : "nothing waiting"} />
            </div>

            <section>
              <h3 className="mb-2 text-sm font-semibold">95% of answers within (ms)</h3>
              <ColumnChart
                title="95th percentile response time"
                unit="ms"
                slots={hours <= 6 ? "5-minute periods" : hours <= 72 ? "hours" : "6-hour periods"}
                data={d.series.map((s) => ({ key: s.at, label: stepLabel(s.at), value: s.p95 ?? 0, display: s.count ? `${ms(s.p95)} (${s.count} requests)` : "No requests" }))}
              />
            </section>

            <section>
              <h3 className="mb-2 text-sm font-semibold">Slowest parts of the API</h3>
              <TimingTable rows={d.routes} label="Route" empty="No requests in this period." />
            </section>

            <section>
              <h3 className="mb-2 text-sm font-semibold">Page loads on people's devices</h3>
              <p className="mb-3 max-w-prose text-sm text-ink-2">The 75th percentile, as Google measures Core Web Vitals: 3 in 4 page loads were at least this fast.</p>
              <ul className="flex flex-col divide-y divide-rule rounded-md border border-rule text-sm">
                {d.vitals.map((v) => (
                  <li key={v.name} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-3 py-2.5">
                    <span>
                      <span className="font-medium">{VITAL_LABEL[v.name]}</span> <span className="text-xs text-ink-3">{v.name}</span>
                      {v.worst_pages.length > 0 && v.rating !== "good" && (
                        <span className="block text-xs text-ink-3">Slowest: {v.worst_pages.map((p) => p.page).join(", ")}</span>
                      )}
                    </span>
                    <span className="tabular">
                      {v.p75 == null ? "-" : v.name === "CLS" ? v.p75.toFixed(2) : ms(v.p75)}{" "}
                      <span className="font-semibold" style={{ color: RATING[v.rating].color }}>
                        {RATING[v.rating].text}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </section>

            <section>
              <h3 className="mb-2 text-sm font-semibold">Background work</h3>
              <TimingTable rows={d.jobs} label="Step" empty="Nothing ran in this period." />
            </section>

            <section>
              <h3 className="mb-2 text-sm font-semibold">AI model</h3>
              <TimingTable rows={d.model} label="Model" empty="The model was not called in this period." />
            </section>
          </div>
        )
      )}
    </Block>
  );
}

// ------------------------------------------------------------------ export

export function ExportData() {
  const { can } = useAuth();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <Block
      title="Export data"
      intro="Everything the business holds, as CSV files in one ZIP: customers, every message, consent, who owned each lead, credits, products, the team (no passwords), settings and the audit log. For moving to another system, or keeping your own copy. The download is recorded in the audit log."
    >
      {!can("data.export") ? (
        <p className="text-sm text-ink-2">Only admins can export the business's data.</p>
      ) : (
        <div className="flex flex-col items-start gap-3">
          <Button
            busy={busy}
            onClick={async () => {
              setBusy(true);
              setError(null);
              try {
                await download("/api/export/business", "lead-desk-export.zip");
                toast.show("Downloaded. It holds customers' personal data: keep it safe.");
              } catch (e) {
                setError(e);
              } finally {
                setBusy(false);
              }
            }}
          >
            <Download className="size-4" aria-hidden /> Download all data (ZIP)
          </Button>
          <p className="max-w-prose text-xs text-ink-3">A person's own data is on their You page (Download my data); a single customer's, on the lead.</p>
          {error ? <ErrorNote error={error} /> : null}
        </div>
      )}
    </Block>
  );
}
