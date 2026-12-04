import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Check, Copy, Download, Link2, Trophy } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Card, Facts, PeriodPicker, Tile, type Period } from "../components/report";
import { Button, Empty, ErrorNote, PageHeader, ScrollX, Spinner } from "../components/ui";
import { api, getToken } from "../lib/api";
import { useAuth } from "../lib/auth";
import { minutesText, shortTime } from "../lib/format";
import type { CreditPolicy, PersonPage, PersonStats, Referral, TeamPage } from "../lib/types";

const pct = (v: number | null) => (v == null ? "-" : `${v}%`);

function signed(n: number): string {
  return n > 0 ? `+${n}` : String(n);
}

/** The credit ledger lines for the period, newest first. */
function Statement({ page }: { page: PersonPage }) {
  if (page.statement.length === 0) {
    return <p className="text-sm text-ink-3">No credits in this period yet.</p>;
  }
  return (
    <ScrollX label="Credit statement">
      <table className="w-full min-w-[28rem] text-left text-sm">
        <thead className="text-ink-3">
          <tr className="border-b border-rule">
            <th className="py-2 pr-3 font-medium">When</th>
            <th className="py-2 pr-3 font-medium">What</th>
            <th className="py-2 text-right font-medium">Credits</th>
          </tr>
        </thead>
        <tbody>
          {page.statement.map((e) => (
            <tr key={e.entry_id} className="border-b border-rule last:border-0">
              <td className="tabular py-2 pr-3 whitespace-nowrap text-ink-3">{shortTime(e.created_at)}</td>
              <td className="py-2 pr-3">
                {e.lead_id ? (
                  <Link to={`/leads/${e.lead_id}`} className="hover:underline">
                    {e.reason}
                  </Link>
                ) : (
                  e.reason
                )}
              </td>
              <td className={`tabular py-2 text-right font-semibold ${e.points < 0 ? "text-danger" : "text-ink"}`}>
                {signed(e.points)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </ScrollX>
  );
}

function Rules() {
  const policy = useQuery({ queryKey: ["credit-policy"], queryFn: () => api<CreditPolicy>("/api/credits/policy"), staleTime: 3600000 });
  if (!policy.data) return null;
  return (
    <Card
      title="How credits work"
      intro={`The same rules for everyone (version ${policy.data.version}). Credits come only from what the system records; nobody can add or change them by hand.`}
    >
      <dl className="flex flex-col gap-2 text-sm">
        {policy.data.rules.map((r) => (
          <div key={r.rule} className="grid grid-cols-[3rem_1fr] gap-3 border-b border-rule pb-2 last:border-0">
            <dt className="tabular text-right font-semibold text-ink">{r.points}</dt>
            <dd>
              <span className="font-medium text-ink">{r.title}.</span> <span className="text-ink-2">{r.explanation}</span>
            </dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

/** Your own link and its QR code. The QR image needs the sign-in token, so it is fetched, not linked. */
function ReferralCard() {
  const ref = useQuery({ queryKey: ["referral"], queryFn: () => api<Referral>("/api/performance/me/referral") });
  const [qr, setQr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const link = ref.data?.link;
  useEffect(() => {
    if (!link) return;
    let url: string | null = null;
    fetch("/api/performance/me/referral/qr.svg", { headers: { Authorization: `Bearer ${getToken()}` } })
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => {
        if (b) {
          url = URL.createObjectURL(b);
          setQr(url);
        }
      })
      .catch(() => undefined);
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [link]);
  if (!ref.data) return null;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link ?? ref.data.code);
      setCopied(true);
    } catch {
      /* clipboard blocked: the link is on screen */
    }
  };
  return (
    <Card title="Your own WhatsApp link" intro={ref.data.note}>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        {qr && <img src={qr} alt="QR code for your WhatsApp link" className="size-36 shrink-0 rounded border border-rule bg-white p-1" />}
        <div className="flex min-w-0 flex-col gap-2">
          <p className="text-sm text-ink-2">
            Your code: <span className="tabular font-semibold tracking-wider text-ink" data-testid="referral-code">{ref.data.code}</span>
          </p>
          {link && <p className="text-xs break-all text-ink-3">{link}</p>}
          <p className="text-xs text-ink-3">The customer's first message will say: “{ref.data.message}”</p>
          <div className="flex flex-wrap gap-2">
            <Button icon={copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />} onClick={copy}>
              {link ? "Copy link" : "Copy code"}
            </Button>
            {qr && (
              <a href={qr} download={`whatsapp-link-${ref.data.code}.svg`}>
                <Button icon={<Download className="size-4" aria-hidden />}>Download QR</Button>
              </a>
            )}
          </div>
        </div>
      </div>
    </Card>
  );
}

function Results({ p, rankedAmong }: { p: PersonStats; rankedAmong: number }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-px border-b border-rule bg-rule lg:grid-cols-4">
        <div className="col-span-2 flex flex-col gap-1 bg-sheet px-5 py-4 lg:col-span-1">
          <span className="flex items-center gap-1.5 text-sm text-ink-2">
            <Trophy className="size-4" aria-hidden />
            Credits
          </span>
          <span className="wide text-[40px] leading-none font-black text-ink" data-testid="credits">
            {p.credits}
          </span>
          <span className="text-xs text-ink-3">
            {p.rank ? `Rank ${p.rank} of ${rankedAmong}` : "Not ranked (inactive)"} · {p.credits_all_time} all time
          </span>
        </div>
        <Tile label="Sales" value={String(p.won)} sub={`Win rate ${pct(p.win_rate_pct)} · ${p.lost} lost`} />
        <Tile
          label="First reply"
          value={minutesText(p.reply.median_minutes)}
          sub={p.reply.replied ? `${pct(p.reply.within_5_min_pct)} within 5 min` : "No replies yet"}
        />
        <Tile label="Open leads" value={`${p.open_leads}`} sub={`Limit ${p.limit}`} />
      </div>
      <div className="grid gap-px bg-rule lg:grid-cols-2">
        <Card title="Leads">
          <Facts
            rows={[
              ["Received in the period", p.received],
              ["Given by an admin", p.received_from_admin],
              ["From your own link", p.received_from_own_link],
              ["Own-link leads that qualified", p.own_link_qualified],
              ["Waiting for your first reply", p.reply.waiting],
            ]}
          />
        </Card>
        <Card title="Speed">
          <Facts
            rows={[
              ["Typical first reply", minutesText(p.reply.median_minutes)],
              ["Within 5 minutes", pct(p.reply.within_5_min_pct)],
              ["Within 60 minutes", pct(p.reply.within_60_min_pct)],
              ["Leads replied to", p.reply.replied],
            ]}
          />
          <p className="text-xs text-ink-3">Timed from when the lead was given to you; leads given outside working hours start at the next working hour.</p>
        </Card>
      </div>
    </>
  );
}

/** A salesperson's own page (no userId), or an admin's view of one salesperson. */
export function Performance() {
  const { userId } = useParams();
  const { can } = useAuth();
  const navigate = useNavigate();
  const [days, setDays] = useState<Period>(30);
  const own = !userId;
  const page = useQuery({
    queryKey: ["performance", userId ?? "me", days],
    queryFn: () => api<PersonPage>(own ? `/api/performance/me?days=${days}` : `/api/performance/users/${userId}?days=${days}`),
    placeholderData: keepPreviousData,
    refetchOnMount: "always", // credits change with every sale and reply: never show an old number
  });
  const p = page.data?.person;
  return (
    <div className="h-full overflow-y-auto bg-steel">
      <PageHeader title={own ? "My performance" : p ? p.name || p.email : "Performance"}>
        <PeriodPicker days={days} onChange={setDays} />
      </PageHeader>
      {!own && can("performance.team") && (
        <button type="button" onClick={() => navigate("/performance")} className="flex items-center gap-1 px-5 pt-3 text-sm text-ink-2 hover:text-ink md:px-8">
          <ArrowLeft className="size-4" aria-hidden /> Team performance
        </button>
      )}
      {page.isPending ? (
        <Spinner label="Loading results" />
      ) : page.isError ? (
        <div className="p-6">
          <ErrorNote error={page.error} />
        </div>
      ) : (
        <div className={`flex flex-col gap-px ${page.isPlaceholderData ? "opacity-60" : ""}`}>
          <Results p={page.data.person} rankedAmong={page.data.ranked_among} />
          <div className="grid gap-px bg-rule lg:grid-cols-[3fr_2fr]">
            <Card title="Credit statement" intro={`Every credit in the last ${days} days, newest first.`}>
              <Statement page={page.data} />
            </Card>
            <div className="flex flex-col gap-px">
              {own && <ReferralCard />}
              <Rules />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/** Admins: every salesperson ranked by credits, and the Unassigned queue. */
export function TeamPerformance() {
  const [days, setDays] = useState<Period>(30);
  const team = useQuery({
    queryKey: ["performance", "team", days],
    queryFn: () => api<TeamPage>(`/api/performance/team?days=${days}`),
    placeholderData: keepPreviousData,
    refetchOnMount: "always",
  });
  const t = team.data;
  return (
    <div className="h-full overflow-y-auto bg-steel">
      <PageHeader title="Team performance">
        <PeriodPicker days={days} onChange={setDays} />
      </PageHeader>
      {team.isPending ? (
        <Spinner label="Loading results" />
      ) : team.isError ? (
        <div className="p-6">
          <ErrorNote error={team.error} />
        </div>
      ) : (
        <div className={`flex flex-col gap-px ${team.isPlaceholderData ? "opacity-60" : ""}`}>
          <div className="grid grid-cols-2 gap-px border-b border-rule bg-rule lg:grid-cols-4">
            <Tile label="Unassigned leads" value={String(t!.queue.unassigned_open)} sub={t!.queue.oldest_waiting_minutes != null ? `Oldest waiting ${minutesText(t!.queue.oldest_waiting_minutes)}` : "Nobody waiting"} />
            <Tile label="Time to assign" value={minutesText(t!.queue.median_minutes_to_assign)} sub={`${t!.queue.assigned_in_period} assigned in the period`} />
            <Tile label="Sales" value={String(t!.totals.won ?? 0)} sub={`${t!.totals.received ?? 0} leads received by the team`} />
            <Tile label="Open leads" value={String(t!.totals.open_leads ?? 0)} sub={`Credits earned: ${t!.totals.credits ?? 0}`} />
          </div>
          <Card title="Salespeople" intro="Ranked by credits in the period. Open someone to see their statement.">
            {t!.people.length === 0 ? (
              <Empty title="No salespeople yet">Add them on the Team page.</Empty>
            ) : (
              <ScrollX label="Salespeople">
                <table className="w-full min-w-[46rem] text-left text-sm">
                  <thead className="text-ink-3">
                    <tr className="border-b border-rule">
                      <th className="py-2 pr-3 font-medium">#</th>
                      <th className="py-2 pr-3 font-medium">Salesperson</th>
                      <th className="py-2 pr-3 text-right font-medium">Credits</th>
                      <th className="py-2 pr-3 text-right font-medium">Sales</th>
                      <th className="py-2 pr-3 text-right font-medium">Win rate</th>
                      <th className="py-2 pr-3 text-right font-medium">First reply</th>
                      <th className="py-2 pr-3 text-right font-medium">Received</th>
                      <th className="py-2 pr-3 text-right font-medium">Own link</th>
                      <th className="py-2 text-right font-medium">Open / limit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {t!.people.map((p) => (
                      <tr key={p.user_id} className={`border-b border-rule last:border-0 ${p.is_active ? "" : "text-ink-3"}`}>
                        <td className="tabular py-2.5 pr-3 font-semibold">{p.rank ?? "-"}</td>
                        <td className="py-2.5 pr-3">
                          <Link to={`/performance/${p.user_id}`} className="font-medium hover:underline">
                            {p.name || p.email}
                          </Link>
                          {!p.is_active && <span className="ml-1 text-xs">(deactivated)</span>}
                        </td>
                        <td className="tabular py-2.5 pr-3 text-right font-semibold">{p.credits}</td>
                        <td className="tabular py-2.5 pr-3 text-right">{p.won}</td>
                        <td className="tabular py-2.5 pr-3 text-right">{pct(p.win_rate_pct)}</td>
                        <td className="tabular py-2.5 pr-3 text-right">
                          {minutesText(p.reply.median_minutes)}
                          {p.reply.waiting > 0 && <span className="block text-xs text-hot">{p.reply.waiting} waiting</span>}
                        </td>
                        <td className="tabular py-2.5 pr-3 text-right">{p.received}</td>
                        <td className="tabular py-2.5 pr-3 text-right">
                          {p.received_from_own_link}
                          {p.received_from_own_link > 0 && <span className="block text-xs text-ink-3">{p.own_link_qualified} qualified</span>}
                        </td>
                        <td className={`tabular py-2.5 text-right ${p.open_leads >= p.limit ? "font-semibold text-hot" : ""}`}>
                          {p.open_leads} / {p.limit}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ScrollX>
            )}
          </Card>
          <Rules />
          <p className="flex items-center gap-1.5 px-5 py-3 text-xs text-ink-3 md:px-8">
            <Link2 className="size-3.5" aria-hidden /> “Own link”: customers who started the chat through the salesperson's own WhatsApp link. A
            high count with few qualified can mean the link is shared with people who are not customers.
          </p>
        </div>
      )}
    </div>
  );
}
