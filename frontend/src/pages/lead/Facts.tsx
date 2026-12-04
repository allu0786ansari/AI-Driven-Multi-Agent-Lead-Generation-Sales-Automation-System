import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { HeatBar, Score, StatusWord } from "../../components/heat";
import { useToast } from "../../components/toasts";
import { Button, Input, Select } from "../../components/ui";
import { api, download } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import {
  consentText,
  dateTime,
  formatCost,
  heatOf,
  rationaleLines,
  shortDate,
  shortTime,
  slotFacts,
  ASSIGN_REASON,
  SOURCE_LABEL,
  TEMPLATE_LABEL,
  windowLeft,
} from "../../lib/format";
import type { Assignee, LeadDetail } from "../../lib/types";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2 border-t border-rule px-5 py-4">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {children}
    </section>
  );
}

function Row({ label, value }: { label: string; value: ReactNode }) {
  if (value == null || value === "") return null;
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-2 text-sm">
      <dt className="text-ink-3">{label}</dt>
      <dd className="min-w-0 break-words text-ink">{value}</dd>
    </div>
  );
}

export function Facts({ lead }: { lead: LeadDetail }) {
  const facts = slotFacts(lead.qualify_slots ?? {});
  const reasons = rationaleLines(lead.score_rationale);
  const source = lead.source ? SOURCE_LABEL[lead.source] ?? lead.source : null;

  return (
    <div className="flex flex-col">
      <div className="flex flex-col gap-3 px-5 pt-5 pb-4">
        <div className="flex items-end justify-between gap-3">
          <Score status={lead.status} score={lead.qualification_score} size="xl" />
          <StatusWord status={lead.status} score={lead.qualification_score} />
        </div>
        <HeatBar
          status={lead.status}
          score={lead.qualification_score}
          warmAt={lead.warm_threshold ?? undefined}
          hotAt={lead.hot_threshold ?? undefined}
        />
        {reasons.length > 0 ? (
          <ul className="flex flex-col gap-1 text-sm">
            {reasons.map((r, i) => (
              <li key={i} className="flex justify-between gap-3">
                <span className="text-ink-2">{r.text}</span>
                {r.points != null && (
                  <span className={`tabular shrink-0 font-medium ${r.points < 0 ? "text-danger" : "text-ink"}`}>
                    {r.points > 0 ? `+${r.points}` : r.points}
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-ink-3">Not scored yet. The score grows as the customer shares what they need.</p>
        )}
        {heatOf(lead.status, lead.qualification_score) === "hot" && !lead.erased_at && <HotCheck lead={lead} />}
      </div>

      <Section title="What they told us">
        {facts.length ? (
          <dl className="flex flex-col gap-1.5">
            {facts.map((f) => (
              <Row key={f.label} label={f.label} value={f.value} />
            ))}
          </dl>
        ) : (
          <p className="text-sm text-ink-3">Nothing yet.</p>
        )}
      </Section>

      <Section title="Contact">
        <dl className="flex flex-col gap-1.5">
          <Row label="Phone" value={lead.contact_phone} />
          <Row label="Email" value={lead.contact_email} />
          <Row label="Instagram" value={lead.instagram_scoped_id ? "Connected" : null} />
          <Row label="Messenger" value={lead.messenger_scoped_id ? "Connected" : null} />
          <Row label="WhatsApp offers" value={lead.erased_at ? null : consentText(lead)} />
          <Row label="Language" value={lead.language} />
        </dl>
      </Section>

      <Section title="Where they came from">
        <dl className="flex flex-col gap-1.5">
          <Row label="Source" value={source} />
          <Row label="Details" value={lead.source_detail} />
          <Row label="Ad" value={lead.ad_id} />
          <Row label="First contact" value={shortTime(lead.created_at)} />
        </dl>
      </Section>

      <Section title="Messaging">
        <dl className="flex flex-col gap-1.5">
          <Row
            label="Free replies"
            value={lead.free_entry_window_expires_at ? `${windowLeft(lead.free_entry_window_expires_at)} (ad window)` : null}
          />
          <Row label="WhatsApp cost" value={formatCost(lead.messaging_cost_estimate)} />
        </dl>
      </Section>

      {lead.follow_up && !lead.erased_at && (
        <Section title="Follow-ups">
          {lead.follow_up.due_at ? (
            <p className="text-sm text-ink">
              Next: {TEMPLATE_LABEL[lead.follow_up.template ?? ""] ?? lead.follow_up.template},{" "}
              <span className="tabular">{dateTime(lead.follow_up.due_at)}</span>
            </p>
          ) : (
            <p className="text-sm text-ink-2">{lead.follow_up.reason}</p>
          )}
          {lead.follow_up.sent > 0 && (
            <p className="text-xs text-ink-3">
              {lead.follow_up.sent} sent so far. Any message from the customer stops the sequence.
            </p>
          )}
        </Section>
      )}

      <Owner lead={lead} />
      <Erase lead={lead} />
    </div>
  );
}

function HotCheck({ lead }: { lead: LeadDetail }) {
  const qc = useQueryClient();
  const answer = useMutation({
    mutationFn: (agree: boolean) => api(`/api/leads/${lead.lead_id}/feedback`, { method: "POST", json: { agree } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lead", lead.lead_id] }),
  });
  if (lead.hot_feedback != null && !answer.isPending) {
    return (
      <p className="flex items-center justify-between gap-2 text-sm text-ink-2">
        {lead.hot_feedback ? "You confirmed this lead is hot." : "You said this lead is not really hot."}
        <button type="button" className="text-ink underline-offset-2 hover:underline" onClick={() => answer.mutate(!lead.hot_feedback)}>
          Change
        </button>
      </p>
    );
  }
  return (
    <div className="flex items-center justify-between gap-2 rounded-md bg-sheet-2 px-3 py-2 text-sm">
      <span className="text-ink">Is this lead really hot?</span>
      <span className="flex gap-1.5">
        <Button onClick={() => answer.mutate(true)} disabled={answer.isPending}>
          Yes
        </Button>
        <Button onClick={() => answer.mutate(false)} disabled={answer.isPending}>
          No
        </Button>
      </span>
    </div>
  );
}

function Erase({ lead }: { lead: LeadDetail }) {
  const canErase = useAuth().can("leads.erase"); // admins only
  const qc = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const erase = useMutation({
    mutationFn: () => api(`/api/leads/${lead.lead_id}/personal-data`, { method: "DELETE" }),
    onSuccess: () => {
      setConfirming(false);
      qc.invalidateQueries({ queryKey: ["lead", lead.lead_id] });
      qc.invalidateQueries({ queryKey: ["leads"] });
      toast.show("Personal data erased.");
    },
    onError: (e: Error) => toast.show(e.message, { tone: "error" }),
  });
  if (lead.erased_at) {
    return (
      <Section title="Personal data">
        <p className="text-sm text-ink-2">
          Erased on {shortDate(lead.erased_at)}. Only the product, score, status and costs are kept, for your numbers.
        </p>
      </Section>
    );
  }
  return (
    <Section title="Personal data">
      {confirming ? (
        <div className="flex flex-col gap-3 rounded-md border border-danger/40 p-3">
          <p className="text-sm text-ink">
            This removes their name, number, IDs and every message for good. The lead stays in your numbers without
            them, and nothing more can be sent to it.
          </p>
          <div className="flex gap-2">
            <Button tone="danger" onClick={() => erase.mutate()} busy={erase.isPending}>
              Erase for good
            </Button>
            <Button tone="ghost" onClick={() => setConfirming(false)}>
              Keep
            </Button>
          </div>
        </div>
      ) : !canErase ? (
        <p className="text-sm text-ink-3">If the customer asks you to delete their data, ask an admin to erase it.</p>
      ) : (
        <div className="flex flex-col items-start gap-2">
          <p className="text-sm text-ink-3">If the customer asks for a copy of their data, or to delete it.</p>
          <Button
            onClick={() =>
              download(`/api/leads/${lead.lead_id}/export`, "customer-data.json").catch((e: Error) => toast.show(e.message, { tone: "error" }))
            }
          >
            Download their data
          </Button>
          <Button tone="danger" onClick={() => setConfirming(true)}>
            Erase personal data
          </Button>
        </div>
      )}
    </Section>
  );
}

/** Who owns the lead and how it got there. Admins can give it to a salesperson (Week 8). */
function Owner({ lead }: { lead: LeadDetail }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const canAssign = can("leads.assign") && !lead.erased_at;
  const closed = lead.status === "converted" || lead.status === "lost";
  const people = useQuery({
    queryKey: ["assignees"],
    queryFn: () => api<Assignee[]>("/api/leads-assignees"),
    enabled: canAssign,
    refetchOnMount: "always", // open-lead counts change all the time
  });
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const assign = useMutation({
    mutationFn: (userId: string | null) =>
      api(`/api/leads/${lead.lead_id}/assign`, { method: "POST", json: { user_id: userId, note } }),
    onSuccess: (_d, userId) => {
      qc.invalidateQueries({ queryKey: ["lead", lead.lead_id] });
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["counts"] });
      qc.invalidateQueries({ queryKey: ["assignees"] });
      const who = people.data?.find((p) => p.user_id === userId);
      toast.show(userId ? `Given to ${who?.name || who?.email}` : "Back in the Unassigned queue");
      setTarget("");
      setNote("");
    },
    onError: (e: Error) => toast.show(e.message, { tone: "error" }),
  });
  const suggested = people.data?.find((p) => p.suggested);
  return (
    <Section title="Owner">
      <dl className="flex flex-col gap-1.5">
        <Row label="Owner" value={lead.assigned_to ?? <span className="font-medium text-hot">Unassigned</span>} />
        <Row label="Brought in by" value={lead.sourced_by ? `${lead.sourced_by} (own link)` : null} />
      </dl>
      {canAssign && (
        <form
          className="mt-1 flex flex-col gap-2"
          aria-label="Assign this lead"
          onSubmit={(e) => {
            e.preventDefault();
            if (target) assign.mutate(target);
          }}
        >
          <Select aria-label="Give to" value={target} onChange={(e) => setTarget(e.target.value)} className="h-9 text-sm">
            <option value="">{lead.assigned_user_id ? "Move to…" : "Give to…"}</option>
            {people.data?.map((p) => (
              <option key={p.user_id} value={p.user_id} disabled={(!p.has_room && !closed) || p.user_id === lead.assigned_user_id}>
                {p.name || p.email} · {p.open_leads}/{p.limit} open
                {p.suggested ? " · suggested" : !p.has_room ? " · full" : ""}
              </option>
            ))}
          </Select>
          {people.data?.length === 0 && <p className="text-xs text-ink-3">No active salespeople. Add one on the Team page.</p>}
          {target && (
            <Input aria-label="Note for the salesperson" placeholder="Note (optional), e.g. speaks Tamil" value={note} onChange={(e) => setNote(e.target.value)} className="h-9" maxLength={500} />
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" tone="primary" disabled={!target} busy={assign.isPending && !!target}>
              {lead.assigned_user_id ? "Move" : "Assign"}
            </Button>
            {!target && suggested && !lead.assigned_user_id && (
              <Button onClick={() => setTarget(suggested.user_id)}>Suggest: {suggested.name || suggested.email}</Button>
            )}
            {lead.assigned_user_id && !target && (
              <Button tone="quiet" busy={assign.isPending} onClick={() => assign.mutate(null)}>
                Back to queue
              </Button>
            )}
          </div>
        </form>
      )}
      {lead.assignments.length > 0 && (
        <ol className="mt-2 flex flex-col gap-1 text-xs text-ink-3" aria-label="Owner history">
          {lead.assignments.map((a, i) => (
            <li key={i}>
              <span className="tabular">{shortTime(a.created_at)}</span> · {ASSIGN_REASON[a.reason] ?? a.reason}
              {a.to_name ? ` → ${a.to_name}` : ""}
              {a.by_name ? ` (by ${a.by_name})` : ""}
              {a.note ? `: “${a.note}”` : ""}
            </li>
          ))}
        </ol>
      )}
      {lead.credits.length > 0 && (
        <div className="mt-2">
          <p className="text-xs font-medium text-ink-2">Credits from this lead</p>
          <ul className="mt-1 flex flex-col gap-0.5 text-xs">
            {lead.credits.map((c) => (
              <li key={c.entry_id} className="flex justify-between gap-2">
                <span className="text-ink-2">
                  {c.user_name ? `${c.user_name}: ` : ""}
                  {c.reason}
                </span>
                <span className={`tabular font-medium ${c.points < 0 ? "text-danger" : "text-ink"}`}>
                  {c.points > 0 ? `+${c.points}` : c.points}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  );
}
