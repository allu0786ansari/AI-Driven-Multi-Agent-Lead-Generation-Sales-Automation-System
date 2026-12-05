/** Week 14 (D-081): the admin's Overview - what needs attention now, today, the team, the system. */
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CircleCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { Card, Facts, Tile } from "../components/report";
import { ErrorNote, PageHeader, ScrollX, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { minutesText, shortTime } from "../lib/format";

export interface OverviewData {
  generated_at: string;
  attention: { level: "bad" | "warn"; text: string; link: string }[];
  leads: { unassigned: number; oldest_unassigned_minutes: number | null; needs_you: number; hot_unanswered: number; open: number };
  today: { new_leads: number; bought: number; messages_in: number; messages_out: number };
  team: {
    user_id: string;
    name: string;
    role: "admin" | "salesperson";
    open_leads: number;
    limit: number | null;
    active_now: boolean;
    last_active_at: string | null;
  }[];
  alerts_unread: number;
  system: {
    status: "ok" | "degraded" | "down";
    checks: { key: string; label: string; status: string; detail: string }[];
    open_errors: number;
    new_errors_24h: number;
    requests_last_hour: number;
    p95_ms_last_hour: number | null;
    error_rate_last_hour: number;
    slow: boolean;
  };
}

const SYSTEM_TEXT = { ok: "Working normally", degraded: "Working, with problems", down: "Not working" };
const SYSTEM_COLOR = { ok: "var(--ok-text)", degraded: "var(--warm-text)", down: "var(--danger)" };

export function Overview() {
  const q = useQuery({
    queryKey: ["overview"],
    queryFn: () => api<OverviewData>("/api/overview"),
    refetchInterval: 30000,
  });
  if (q.isPending) return <Spinner />;
  if (q.isError)
    return (
      <div className="p-6">
        <ErrorNote error={q.error} />
      </div>
    );
  const d = q.data;
  const active = d.team.filter((t) => t.active_now).length;

  return (
    <div className="h-full overflow-y-auto">
      <PageHeader title="Overview">
        <span className="text-sm text-ink-3">Updated {shortTime(d.generated_at)}</span>
      </PageHeader>

      <section aria-labelledby="attention" className="border-b border-rule bg-sheet px-5 py-4 md:px-8">
        <h2 id="attention" className="sr-only">
          Needs attention
        </h2>
        {d.attention.length === 0 ? (
          <p className="flex items-center gap-2 text-sm font-medium text-ok-text">
            <CircleCheck className="size-4" aria-hidden /> Nothing needs you right now.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {d.attention.map((a) => (
              <li key={a.text}>
                <Link
                  to={a.link}
                  className={`flex items-start gap-2 text-sm font-medium hover:underline ${a.level === "bad" ? "text-danger" : "text-warm-text"}`}
                >
                  <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                  {a.text}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="grid grid-cols-2 gap-px border-b border-rule bg-rule md:grid-cols-4">
        <Tile label="New leads today" value={String(d.today.new_leads)} sub={`${d.today.bought} bought today`} />
        <Tile
          label="Waiting for an owner"
          value={String(d.leads.unassigned)}
          sub={d.leads.oldest_unassigned_minutes != null ? `oldest ${minutesText(d.leads.oldest_unassigned_minutes)}` : "none waiting"}
        />
        <Tile label="Needs a person" value={String(d.leads.needs_you)} sub={`${d.leads.open} open leads in all`} />
        <Tile label="Messages today" value={String(d.today.messages_in + d.today.messages_out)} sub={`${d.today.messages_in} in, ${d.today.messages_out} out`} />
      </div>

      <div className="grid gap-px bg-rule lg:grid-cols-2">
        <Card title="Team" intro={`${active} of ${d.team.length} signed in and active in the last 15 minutes.`}>
          <ScrollX label="Team">
            <table className="w-full min-w-[420px] text-sm">
              <thead>
                <tr className="border-b border-rule text-left text-ink-2">
                  <th className="py-1.5 font-medium">Person</th>
                  <th className="py-1.5 text-right font-medium">Open leads</th>
                  <th className="py-1.5 text-right font-medium">Last active</th>
                </tr>
              </thead>
              <tbody>
                {d.team.map((t) => (
                  <tr key={t.user_id} className="border-b border-rule last:border-0">
                    <td className="py-1.5">
                      <span className="flex items-center gap-2">
                        <span
                          className="size-2 shrink-0 rounded-full"
                          style={{ background: t.active_now ? "var(--ok)" : "var(--rule)" }}
                          aria-hidden
                        />
                        {t.role === "salesperson" ? (
                          <Link to={`/performance/${t.user_id}`} className="hover:underline">
                            {t.name}
                          </Link>
                        ) : (
                          t.name
                        )}
                        <span className="sr-only">{t.active_now ? "(active now)" : ""}</span>
                        {t.role === "admin" && <span className="text-xs text-ink-3">Admin</span>}
                      </span>
                    </td>
                    <td className={`tabular py-1.5 text-right ${t.limit && t.open_leads >= t.limit ? "font-semibold text-warm-text" : ""}`}>
                      {t.limit ? `${t.open_leads} / ${t.limit}` : "-"}
                    </td>
                    <td className="py-1.5 text-right text-ink-2">{t.active_now ? "Now" : t.last_active_at ? shortTime(t.last_active_at) : "Signed out"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollX>
          <Link to="/team" className="text-sm font-medium underline">
            Manage the team
          </Link>
        </Card>

        <Card title="System" intro="The server, the background work and how fast the dashboard answers.">
          <p className="text-[17px] font-semibold" style={{ color: SYSTEM_COLOR[d.system.status] }}>
            {SYSTEM_TEXT[d.system.status]}
          </p>
          <Facts
            rows={[
              ["Open errors", <Link key="e" to="/settings/errors" className="underline">{`${d.system.open_errors}${d.system.new_errors_24h ? ` (${d.system.new_errors_24h} new today)` : ""}`}</Link>],
              [
                "Answers in the last hour",
                <Link key="p" to="/settings/performance" className="underline">
                  {d.system.requests_last_hour
                    ? `95% within ${d.system.p95_ms_last_hour} ms (${d.system.requests_last_hour} requests)`
                    : "No requests yet"}
                </Link>,
              ],
              ["Server errors in the last hour", `${(d.system.error_rate_last_hour * 100).toFixed(1)}%`],
              ["Unread alerts", <Link key="a" to="/alerts" className="underline">{String(d.alerts_unread)}</Link>],
              ...d.system.checks
                .filter((c) => c.status !== "off")
                .map((c): [string, string] => [c.label, c.status === "ok" ? "OK" : c.detail]),
            ]}
          />
        </Card>
      </div>
    </div>
  );
}
