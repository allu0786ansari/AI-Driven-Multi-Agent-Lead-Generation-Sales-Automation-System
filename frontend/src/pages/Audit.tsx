import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Download, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, Input, PageHeader, Select, Spinner } from "../components/ui";
import { api, download } from "../lib/api";
import { dateTime, dayLabel, clockTime } from "../lib/format";

export interface AuditEntry {
  audit_id: string;
  created_at: string;
  actor: string;
  actor_user_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  detail: Record<string, unknown>;
  ip: string | null;
  seq: number | null;
  category: string;
  label: string;
  target_name: string | null;
  summary: string;
}

interface Meta {
  categories: { key: string; label: string }[];
  actions: { action: string; label: string; category: string }[];
  people: { user_id: string; name: string }[];
}

export interface ChainReport {
  intact: boolean;
  checked: number;
  unsealed: number;
  head_seq: number | null;
  head_hash: string | null;
  problem: string | null;
  problem_seq: number | null;
  problem_audit_id: string | null;
}

const PAGE = 50;
const FILTERS = ["category", "actor_user_id", "target_id", "from_date", "to_date"] as const;

const TONE: Record<string, string> = {
  sign_in: "var(--ink-2)",
  team: "var(--warm-text)",
  settings: "var(--chart)",
  catalog: "var(--ok-text)",
  leads: "var(--hot-text)",
  alerts: "var(--ink-2)",
  follow_ups: "var(--ok-text)",
};

/** Who changed what, for admins (Week 10, D-054): filters, plain words, CSV, and the chain check. */
export function Audit() {
  const [params, setParams] = useSearchParams();
  const toast = useToast();
  const [exporting, setExporting] = useState(false);
  const query = new URLSearchParams();
  for (const k of FILTERS) if (params.get(k)) query.set(k, params.get(k)!);
  const qs = query.toString();

  const meta = useQuery({ queryKey: ["audit", "meta"], queryFn: () => api<Meta>("/api/audit/meta") });
  const chain = useQuery({ queryKey: ["audit", "verify"], queryFn: () => api<ChainReport>("/api/audit/verify") });
  const list = useInfiniteQuery({
    queryKey: ["audit", "list", qs],
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      api<AuditEntry[]>(`/api/audit?limit=${PAGE}${qs ? `&${qs}` : ""}${pageParam ? `&before=${encodeURIComponent(pageParam)}` : ""}`),
    getNextPageParam: (last) => (last.length === PAGE ? last[last.length - 1].created_at : undefined),
  });

  const set = (key: (typeof FILTERS)[number], value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const rows = list.data?.pages.flat() ?? [];
  const aboutName = params.get("target_id") ? (rows.find((r) => r.target_id === params.get("target_id"))?.target_name ?? "one item") : null;

  const exportCsv = async () => {
    setExporting(true);
    try {
      await download(`/api/audit/export${qs ? `?${qs}` : ""}`, "audit-log.csv");
    } catch (e) {
      toast.show((e as Error).message, { tone: "error" });
    } finally {
      setExporting(false);
    }
  };

  let lastDay = "";
  return (
    <div className="h-full overflow-y-auto bg-sheet">
      <PageHeader title="Audit log">
        <Button busy={exporting} onClick={exportCsv} icon={<Download className="size-4" aria-hidden />}>
          Export CSV
        </Button>
      </PageHeader>
      <p className="max-w-prose px-5 pt-4 text-sm text-ink-2 md:px-8">
        Who changed what: sign-ins, the team, settings, products, leads given out and data erased. Entries can't be changed or deleted, and
        each is chained to the one before it, so any change made behind the dashboard's back shows up below.
      </p>
      <ChainBanner chain={chain} />

      <div className="flex flex-wrap items-end gap-2 px-5 pt-5 md:px-8" role="group" aria-label="Filters">
        <Select aria-label="What" value={params.get("category") ?? ""} onChange={(e) => set("category", e.target.value)} className="h-9 w-auto text-sm">
          <option value="">Everything</option>
          {meta.data?.categories.map((c) => (
            <option key={c.key} value={c.key}>
              {c.label}
            </option>
          ))}
        </Select>
        <Select aria-label="Who" value={params.get("actor_user_id") ?? ""} onChange={(e) => set("actor_user_id", e.target.value)} className="h-9 w-auto text-sm">
          <option value="">Anyone</option>
          {meta.data?.people.map((p) => (
            <option key={p.user_id} value={p.user_id}>
              {p.name}
            </option>
          ))}
        </Select>
        <label className="flex items-center gap-1.5 text-sm text-ink-2">
          From
          <Input type="date" aria-label="From" value={params.get("from_date") ?? ""} onChange={(e) => set("from_date", e.target.value)} className="h-9 w-auto" />
        </label>
        <label className="flex items-center gap-1.5 text-sm text-ink-2">
          to
          <Input type="date" aria-label="To" value={params.get("to_date") ?? ""} onChange={(e) => set("to_date", e.target.value)} className="h-9 w-auto" />
        </label>
        {aboutName && (
          <span className="inline-flex h-9 items-center gap-1 rounded-md bg-sheet-2 px-2 text-sm">
            About {aboutName}
            <button type="button" aria-label="Show everything again" onClick={() => set("target_id", "")} className="text-ink-3 hover:text-ink">
              <X className="size-4" />
            </button>
          </span>
        )}
      </div>

      {list.isPending ? (
        <Spinner />
      ) : list.isError ? (
        <div className="p-6">
          <ErrorNote error={list.error} />
        </div>
      ) : rows.length === 0 ? (
        <p className="px-8 py-10 text-ink-2">Nothing matches these filters.</p>
      ) : (
        <ol className="max-w-4xl px-2 pt-3 pb-8 md:px-5" aria-label="Audit entries">
          {rows.map((r) => {
            const day = dayLabel(r.created_at);
            const header = day !== lastDay ? day : null;
            lastDay = day;
            const broken = chain.data && !chain.data.intact && r.audit_id === chain.data.problem_audit_id;
            return (
              <li key={r.audit_id}>
                {header && <h2 className="px-3 pt-4 pb-1 text-xs font-semibold tracking-wide text-ink-3 uppercase">{header}</h2>}
                <details className={`group border-b border-rule px-3 py-2.5 ${broken ? "bg-danger/10" : ""}`}>
                  <summary className="flex cursor-pointer list-none items-baseline gap-3">
                    <span className="tabular w-12 shrink-0 text-xs text-ink-3">{clockTime(r.created_at)}</span>
                    <span className="min-w-0 flex-1">
                      <span className="mr-2 inline-block rounded px-1.5 text-xs font-medium" style={{ color: TONE[r.category] ?? "var(--ink-2)", border: `1px solid ${TONE[r.category] ?? "var(--rule)"}` }}>
                        {r.label}
                      </span>
                      <span className="text-sm">{r.summary}</span>
                    </span>
                    <span className="tabular shrink-0 text-xs text-ink-3">{r.seq ? `#${r.seq}` : "new"}</span>
                  </summary>
                  <div className="mt-2 ml-15 flex flex-col gap-1 text-xs text-ink-2">
                    <span>
                      {dateTime(r.created_at)} · by {r.actor}
                      {r.ip ? ` · from ${r.ip}` : ""}
                    </span>
                    {r.target_id && r.target_type !== "setting" && (
                      <button type="button" className="w-fit underline hover:text-ink" onClick={() => set("target_id", r.target_id!)}>
                        Everything about {r.target_name ?? "this"}
                      </button>
                    )}
                    {Object.keys(r.detail).length > 0 && (
                      <pre className="max-w-full rounded bg-sheet-2 p-2 text-[11px] whitespace-pre-wrap [overflow-wrap:anywhere]">{JSON.stringify(r.detail, null, 2)}</pre>
                    )}
                  </div>
                </details>
              </li>
            );
          })}
          {list.hasNextPage && (
            <li className="pt-4">
              <Button busy={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
                Show older
              </Button>
            </li>
          )}
        </ol>
      )}
    </div>
  );
}

function ChainBanner({ chain }: { chain: ReturnType<typeof useQuery<ChainReport>> }) {
  if (chain.isPending) return null;
  if (chain.isError) return <div className="px-5 pt-4 md:px-8"><ErrorNote error={chain.error} /></div>;
  const c = chain.data!;
  if (!c.intact) {
    return (
      <div role="alert" className="mx-5 mt-4 flex max-w-3xl gap-3 rounded-md border border-danger/50 bg-danger/5 p-3 text-sm md:mx-8">
        <ShieldAlert className="mt-0.5 size-5 shrink-0 text-danger" aria-hidden />
        <div>
          <p className="font-semibold text-danger">The audit log was changed outside the dashboard</p>
          <p className="mt-1 text-ink-2">
            {c.problem} Entries before that ({c.checked}) are intact. Restore yesterday's backup to compare, and check who has access to the server.
          </p>
        </div>
      </div>
    );
  }
  return (
    <p className="mx-5 mt-4 flex max-w-3xl items-center gap-2 text-sm text-ok md:mx-8" data-testid="chain-status">
      <ShieldCheck className="size-4 shrink-0" aria-hidden />
      <span>
        Intact: {c.checked} entries checked{c.head_seq ? `, latest #${c.head_seq}` : ""}.
        {c.head_hash && (
          <span className="text-ink-3" title={c.head_hash}>
            {" "}
            Fingerprint {c.head_hash.slice(0, 8)}…{c.head_hash.slice(-4)}
          </span>
        )}
      </span>
    </p>
  );
}
