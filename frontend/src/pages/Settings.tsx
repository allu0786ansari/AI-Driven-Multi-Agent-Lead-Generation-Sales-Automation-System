import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, Field, Input, PageHeader, Select, Spinner, Textarea } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime, displayName, TEMPLATE_LABEL } from "../lib/format";
import { AlertRouting, BusinessProfile, Messaging, Rates, Templates } from "./SettingsAdmin";
import { Errors, ExportData, PerformanceMonitor } from "./SettingsOps";
import type { NurtureConfig, NurtureParam, Product, QualificationConfig, Slot, Template, Upcoming } from "../lib/types";

const WEIGHT_LABEL: Record<string, string> = {
  product: "Names a product",
  budget_known: "Gives a budget",
  budget_fits: "Budget covers the product",
  timeline_soon: "Buying today or this week",
  timeline_this_month: "Buying this month",
  timeline_later: "Buying later",
  quantity_known: "Says how many",
  bulk: "Bulk order",
  city: "Gives a delivery city",
  intent_high: "Ready to buy",
  intent_medium: "Asks about price or stock",
  engaged: "Sent 2 or more messages",
  negative_sentiment: "Sounds unhappy",
};

const SLOT_LABEL: Record<Slot, string> = {
  product: "Product",
  quantity: "Quantity",
  timeline: "When they'll buy",
  city: "Delivery city",
  budget: "Budget",
};

/** A settings section. `editable={false}` shows it read-only (the server refuses changes too). */
export function Block({ title, intro, children, editable = true }: { title: string; intro: string; children: ReactNode; editable?: boolean }) {
  return (
    <section className="border-b border-rule px-5 py-8 md:px-8">
      <h2 className="text-[19px] font-semibold">{title}</h2>
      <p className="mt-1 max-w-prose text-sm text-ink-2">{intro}</p>
      {!editable && <p className="mt-2 text-xs font-medium text-ink-3">Only an admin can change these.</p>}
      <fieldset disabled={!editable} className="mt-5 min-w-0 disabled:opacity-90">
        {children}
      </fieldset>
    </section>
  );
}

/** Settings sections, each at /settings/<key> (Week 9). */
export const SECTIONS: { key: string; label: string; render: () => ReactNode }[] = [
  { key: "business", label: "Business", render: () => <BusinessProfile /> },
  { key: "scoring", label: "Questions and scoring", render: () => <Qualification /> },
  { key: "leads", label: "Giving out leads", render: () => <LeadAssignment /> },
  { key: "follow-ups", label: "Follow-ups", render: () => <FollowUps /> },
  { key: "replies", label: "Replies and comments", render: () => <Messaging /> },
  { key: "templates", label: "WhatsApp templates", render: () => <Templates /> },
  { key: "prices", label: "Message prices", render: () => <Rates /> },
  { key: "alerts", label: "Who gets alerts", render: () => <AlertRouting /> },
  { key: "links", label: "Post and ad links", render: () => <ContentLinks /> },
  { key: "customer-data", label: "Customer data", render: () => <CustomerData /> },
  { key: "privacy", label: "Privacy notice", render: () => <PrivacySettings /> },
  { key: "before", label: "Before automation", render: () => <Baseline /> },
  { key: "go-live", label: "Go-live checklist", render: () => <GoLive /> },
  { key: "system", label: "System", render: () => <System /> },
  { key: "errors", label: "Errors", render: () => <Errors /> }, // Week 14
  { key: "performance", label: "Performance", render: () => <PerformanceMonitor /> },
  { key: "export", label: "Export data", render: () => <ExportData /> },
];

export function Settings() {
  const { section } = useParams();
  const current = SECTIONS.find((s) => s.key === section) ?? SECTIONS[0];
  const activeLink = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    // On a phone the sections are a row that scrolls sideways: keep the open one in view.
    activeLink.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [current.key]);
  return (
    <div className="flex h-full flex-col bg-sheet">
      <PageHeader title="Settings" />
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <nav aria-label="Settings sections" className="shrink-0 border-b border-rule md:w-56 md:overflow-y-auto md:border-r md:border-b-0 md:py-4">
          <ul className="flex gap-0.5 overflow-x-auto px-3 [scrollbar-width:none] md:flex-col md:gap-0 md:px-2">
            {SECTIONS.map((s) => {
              const active = s.key === current.key;
              return (
                <li key={s.key} className="shrink-0">
                  <Link
                    ref={active ? activeLink : undefined}
                    to={`/settings/${s.key}`}
                    aria-current={active ? "page" : undefined}
                    className={`block border-b-2 px-2 pt-2 pb-2.5 text-sm font-medium whitespace-nowrap md:rounded-md md:border-b-0 md:px-3 md:py-2 ${
                      active ? "border-ink text-ink md:bg-ink/5" : "border-transparent text-ink-3 hover:text-ink"
                    }`}
                  >
                    {s.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="max-w-3xl">{current.render()}</div>
        </div>
      </div>
    </div>
  );
}

function Qualification() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "qualification"], queryFn: () => api<QualificationConfig>("/api/settings/qualification") });
  const [cfg, setCfg] = useState<QualificationConfig | null>(null);
  useEffect(() => {
    if (remote.data) setCfg(structuredClone(remote.data));
  }, [remote.data]);
  const save = useMutation({
    mutationFn: (c: QualificationConfig) => api<QualificationConfig>("/api/settings/qualification", { method: "PUT", json: c }),
    onSuccess: (c) => {
      qc.setQueryData(["settings", "qualification"], c);
      toast.show("Saved. New scores apply from each customer's next message.");
    },
  });

  if (remote.isPending || !cfg) return <Spinner />;
  if (remote.isError) return <ErrorNote error={remote.error} />;
  const dirty = JSON.stringify(cfg) !== JSON.stringify(remote.data);
  const unused = (Object.keys(SLOT_LABEL) as Slot[]).filter((s) => !cfg.questions.some((q) => q.slot === s));
  const move = (i: number, d: -1 | 1) =>
    setCfg((c) => {
      const qs = [...c!.questions];
      [qs[i], qs[i + d]] = [qs[i + d], qs[i]];
      return { ...c!, questions: qs };
    });

  return (
    <>
      <Block
        editable={editable}
        title="Questions the assistant asks"
        intro="Each reply ends with the first question in this list that the customer hasn't answered yet. Put the most useful first."
      >
        <ol className="flex flex-col gap-2">
          {cfg.questions.map((q, i) => (
            <li key={q.slot} className="flex items-center gap-2">
              <span className="tabular w-5 text-sm text-ink-3">{i + 1}</span>
              <span className="w-32 shrink-0 text-sm font-medium">{SLOT_LABEL[q.slot]}</span>
              <Input
                aria-label={`Question about ${SLOT_LABEL[q.slot]}`}
                value={q.question}
                onChange={(e) => setCfg((c) => ({ ...c!, questions: c!.questions.map((x, j) => (j === i ? { ...x, question: e.target.value } : x)) }))}
                className="h-9"
              />
              <Button tone="ghost" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)} className="px-2">
                <ArrowUp className="size-4" />
              </Button>
              <Button tone="ghost" aria-label="Move down" disabled={i === cfg.questions.length - 1} onClick={() => move(i, 1)} className="px-2">
                <ArrowDown className="size-4" />
              </Button>
              <Button
                tone="ghost"
                aria-label={`Stop asking about ${SLOT_LABEL[q.slot]}`}
                onClick={() => setCfg((c) => ({ ...c!, questions: c!.questions.filter((_, j) => j !== i) }))}
                className="px-2"
              >
                <Trash2 className="size-4" />
              </Button>
            </li>
          ))}
        </ol>
        {unused.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2">
            {unused.map((s) => (
              <Button
                key={s}
                icon={<Plus className="size-4" aria-hidden />}
                onClick={() => setCfg((c) => ({ ...c!, questions: [...c!.questions, { slot: s, question: `Your question about ${SLOT_LABEL[s].toLowerCase()}?` }] }))}
              >
                Ask about {SLOT_LABEL[s].toLowerCase()}
              </Button>
            ))}
          </div>
        )}
      </Block>

      <Block
        editable={editable}
        title="What makes a lead hot"
        intro="Each thing the customer tells us adds points, up to 100. Leads at or above the hot line alert you right away."
      >
        <div className="grid max-w-md grid-cols-2 gap-4">
          <Field label="Hot from" htmlFor="hot">
            <Input id="hot" type="number" min={1} max={100} value={cfg.hot_threshold} onChange={(e) => setCfg({ ...cfg, hot_threshold: Number(e.target.value) })} />
          </Field>
          <Field label="Warm from" htmlFor="warm">
            <Input id="warm" type="number" min={0} max={99} value={cfg.warm_threshold} onChange={(e) => setCfg({ ...cfg, warm_threshold: Number(e.target.value) })} />
          </Field>
        </div>
        <table className="mt-6 w-full max-w-md text-sm">
          <thead>
            <tr className="border-b border-rule text-left text-ink-3">
              <th className="py-2 font-medium">The customer…</th>
              <th className="w-24 py-2 text-right font-medium">Points</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(cfg.weights).map(([k, v]) => (
              <tr key={k} className="border-b border-rule">
                <td className="py-1.5">
                  {WEIGHT_LABEL[k] ?? k}
                  {k === "bulk" && <span className="text-ink-3"> (at least {cfg.bulk_threshold})</span>}
                </td>
                <td className="py-1.5 text-right">
                  <Input
                    aria-label={`Points for: ${WEIGHT_LABEL[k] ?? k}`}
                    type="number"
                    min={-100}
                    max={100}
                    value={v}
                    onChange={(e) => setCfg({ ...cfg, weights: { ...cfg.weights, [k]: Number(e.target.value) } })}
                    className="tabular h-8 w-20 text-right"
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mt-6 flex items-center gap-3">
          <Button tone="primary" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate(cfg)}>
            Save scoring and questions
          </Button>
          {dirty && (
            <Button tone="ghost" onClick={() => setCfg(structuredClone(remote.data!))}>
              Discard changes
            </Button>
          )}
        </div>
        {save.isError && (
          <div className="mt-3">
            <ErrorNote error={save.error} />
          </div>
        )}
      </Block>
    </>
  );
}

const PARAM_LABEL: Record<NurtureParam, string> = { first_name: "first name", product: "product", offer: "offer" };
const PARAMS_BY_COUNT: NurtureParam[][] = [[], ["first_name"], ["first_name", "product"], ["first_name", "product", "offer"]];

function FollowUps() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "nurture"], queryFn: () => api<NurtureConfig>("/api/settings/nurture") });
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => api<{ templates: Template[] }>("/api/templates"), staleTime: 600_000 });
  const upcoming = useQuery({ queryKey: ["nurture", "upcoming"], queryFn: () => api<Upcoming>("/api/nurture/upcoming") });
  const [cfg, setCfg] = useState<NurtureConfig | null>(null);
  useEffect(() => {
    if (remote.data) setCfg(structuredClone(remote.data));
  }, [remote.data]);
  const save = useMutation({
    mutationFn: (c: NurtureConfig) => api<NurtureConfig>("/api/settings/nurture", { method: "PUT", json: c }),
    onSuccess: (c) => {
      qc.setQueryData(["settings", "nurture"], c);
      qc.invalidateQueries({ queryKey: ["nurture"] });
      toast.show("Saved. Every lead's next follow-up is worked out again within a few minutes.");
    },
  });
  const run = useMutation({
    mutationFn: () => api<Record<string, number>>("/api/nurture/run", { method: "POST" }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["nurture"] });
      toast.show(r.sent ? `${r.sent} follow-up${r.sent > 1 ? "s" : ""} sent.` : "Nothing due right now.");
    },
    onError: (e: Error) => toast.show(e.message, { tone: "error" }),
  });

  if (remote.isPending || !cfg) return <Spinner />;
  if (remote.isError) return <ErrorNote error={remote.error} />;
  const dirty = JSON.stringify(cfg) !== JSON.stringify(remote.data);
  const names = [...new Set([...(templates.data?.templates ?? []).map((t) => t.name), ...cfg.steps.map((st) => st.template)])];
  const paramCount = (name: string) => templates.data?.templates.find((t) => t.name === name)?.param_count;
  const setStep = (i: number, patch: Partial<NurtureConfig["steps"][number]>) =>
    setCfg((c) => ({ ...c!, steps: c!.steps.map((st, j) => (j === i ? { ...st, ...patch } : st)) }));

  return (
    <Block
      editable={editable}
      title="Follow-ups"
      intro="When a customer who agreed to offers goes quiet, an approved WhatsApp template reminds them. Any message from the customer stops the sequence; it starts again if they go quiet again. Never sent to someone who opted out, a lead marked Contacted, Bought or Lost, or while you are handling the conversation."
    >
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={cfg.enabled} onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })} className="size-4" />
        Send follow-ups
      </label>

      <ol className={`mt-5 flex flex-col gap-3 ${cfg.enabled ? "" : "opacity-50"}`}>
        {cfg.steps.map((st, i) => (
          <li key={i} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="tabular w-5 text-ink-3">{i + 1}</span>
            <span>After</span>
            <Input
              aria-label={`Follow-up ${i + 1}: days without a reply`}
              type="number"
              min={0.5}
              max={60}
              step={0.5}
              value={st.after_days}
              onChange={(e) => setStep(i, { after_days: Number(e.target.value) })}
              className="tabular h-9 w-20 text-right"
            />
            <span>days quiet, send</span>
            <Select
              aria-label={`Follow-up ${i + 1}: template`}
              value={st.template}
              onChange={(e) => {
                const n = paramCount(e.target.value);
                setStep(i, { template: e.target.value, ...(n != null && n <= 3 ? { params: PARAMS_BY_COUNT[n] } : {}) });
              }}
              className="h-9 w-56"
            >
              {names.map((n) => (
                <option key={n} value={n}>
                  {TEMPLATE_LABEL[n] ? `${TEMPLATE_LABEL[n]} (${n})` : n}
                </option>
              ))}
            </Select>
            <Button
              tone="ghost"
              aria-label={`Remove follow-up ${i + 1}`}
              disabled={cfg.steps.length === 1}
              onClick={() => setCfg({ ...cfg, steps: cfg.steps.filter((_, j) => j !== i) })}
              className="px-2"
            >
              <Trash2 className="size-4" />
            </Button>
            <span className="basis-full pl-7 text-xs text-ink-3">
              Fills in: {st.params.map((x) => PARAM_LABEL[x]).join(", ") || "nothing"}
              {st.params.includes("offer") && !cfg.offer_text.trim() ? ". Skipped until you add an offer below." : ""}
            </span>
          </li>
        ))}
      </ol>
      {cfg.steps.length < 5 && (
        <Button
          className="mt-3"
          icon={<Plus className="size-4" aria-hidden />}
          onClick={() => {
            const last = cfg.steps[cfg.steps.length - 1];
            setCfg({ ...cfg, steps: [...cfg.steps, { after_days: (last?.after_days ?? 0) + 3, template: last?.template ?? "nurture_followup_1", params: ["first_name", "product"] }] });
          }}
        >
          Add a follow-up
        </Button>
      )}

      <div className="mt-6 grid max-w-xl gap-4 sm:grid-cols-2">
        <Field label="Offer for the offer template" htmlFor="offer" hint={'Fills the offer, e.g. "free delivery in Chennai this week".'}>
          <Input id="offer" value={cfg.offer_text} maxLength={200} onChange={(e) => setCfg({ ...cfg, offer_text: e.target.value })} />
        </Field>
        <Field label="Most follow-ups per customer" htmlFor="maxper" hint="Counted over all time, not per quiet spell.">
          <Input id="maxper" type="number" min={1} max={20} value={cfg.max_per_lead} onChange={(e) => setCfg({ ...cfg, max_per_lead: Number(e.target.value) })} />
        </Field>
        <Field label="Don't start after (days quiet)" htmlFor="maxquiet" hint="Customers quiet longer than this get no new follow-ups.">
          <Input id="maxquiet" type="number" min={1} max={365} value={cfg.max_quiet_days} onChange={(e) => setCfg({ ...cfg, max_quiet_days: Number(e.target.value) })} />
        </Field>
        <div className="hidden sm:block" />
        <Field label="Send from (hour)" htmlFor="fromh" hint="Business time zone, 24-hour clock.">
          <Input id="fromh" type="number" min={0} max={23} value={cfg.send_from_hour} onChange={(e) => setCfg({ ...cfg, send_from_hour: Number(e.target.value) })} />
        </Field>
        <Field label="Until (hour)" htmlFor="untilh">
          <Input id="untilh" type="number" min={1} max={24} value={cfg.send_until_hour} onChange={(e) => setCfg({ ...cfg, send_until_hour: Number(e.target.value) })} />
        </Field>
      </div>

      <div className="mt-6 flex items-center gap-3">
        <Button tone="primary" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate(cfg)}>
          Save follow-ups
        </Button>
        {dirty && (
          <Button tone="ghost" onClick={() => setCfg(structuredClone(remote.data!))}>
            Discard changes
          </Button>
        )}
      </div>
      {save.isError && (
        <div className="mt-3">
          <ErrorNote error={save.error} />
        </div>
      )}

      <div className="mt-8 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">Planned next</h3>
          <Button onClick={() => run.mutate()} busy={run.isPending}>
            Check now
          </Button>
        </div>
        {upcoming.data && upcoming.data.upcoming.length > 0 ? (
          <ul className="flex flex-col text-sm">
            {upcoming.data.upcoming.map((u) => (
              <li key={u.lead_id} className="flex flex-wrap justify-between gap-x-4 border-b border-rule py-1.5 last:border-0">
                <span>
                  {displayName({ name: u.name, contact_phone: null })}
                  {u.product_interest && <span className="text-ink-3"> about {u.product_interest}</span>}
                </span>
                <span className="tabular text-ink-2">
                  Follow-up {u.step}, {dateTime(u.due_at)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-ink-3">Nothing planned. Follow-ups are planned for customers who agreed to offers and went quiet.</p>
        )}
        {upcoming.data && <p className="text-xs text-ink-3">{upcoming.data.sent_last_7_days} sent in the last 7 days.</p>}
      </div>
    </Block>
  );
}

interface AssignmentConfig {
  max_open_leads: number;
  work_from_hour: number;
  work_until_hour: number;
}

/** Week 8: how many open leads an admin may give one salesperson, and working hours. */
function LeadAssignment() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "assignment"], queryFn: () => api<AssignmentConfig>("/api/settings/assignment") });
  const [form, setForm] = useState<AssignmentConfig | null>(null);
  useEffect(() => {
    if (remote.data) setForm(remote.data);
  }, [remote.data]);
  const save = useMutation({
    mutationFn: () => api<AssignmentConfig>("/api/settings/assignment", { method: "PUT", json: form }),
    onSuccess: (d) => {
      qc.setQueryData(["settings", "assignment"], d);
      qc.invalidateQueries({ queryKey: ["assignees"] });
      toast.show("Saved.");
    },
  });
  const hours = Array.from({ length: 25 }, (_, h) => h);
  const set = (k: keyof AssignmentConfig, v: number) => setForm((f) => (f ? { ...f, [k]: v } : f));
  return (
    <Block
      editable={editable}
      title="Giving out leads"
      intro="New leads wait in Leads → Unassigned until an admin gives them to a salesperson. A customer who starts the chat through a salesperson's own link goes straight to them."
    >
      {!form ? (
        <Spinner />
      ) : (
        <form
          className="flex max-w-xl flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field
            label="Open leads per salesperson"
            htmlFor="a-max"
            hint="An admin can't give a lead to someone who already has this many open (not Bought or Lost). Set a different limit for one person on the Team page."
          >
            <Input id="a-max" type="number" min={1} max={500} required value={form.max_open_leads} onChange={(e) => set("max_open_leads", Number(e.target.value))} className="h-9 w-28" />
          </Field>
          <Field
            label="Working hours"
            htmlFor="a-from"
            hint="Reply times are counted from when a lead is given; a lead given outside these hours starts the clock at the next working hour."
          >
            <div className="flex items-center gap-2">
              <Select id="a-from" aria-label="Working from" value={form.work_from_hour} onChange={(e) => set("work_from_hour", Number(e.target.value))} className="h-9 w-28">
                {hours.slice(0, 24).map((h) => (
                  <option key={h} value={h}>{`${String(h).padStart(2, "0")}:00`}</option>
                ))}
              </Select>
              <span className="text-sm text-ink-2">to</span>
              <Select aria-label="Working until" value={form.work_until_hour} onChange={(e) => set("work_until_hour", Number(e.target.value))} className="h-9 w-28">
                {hours.slice(1).map((h) => (
                  <option key={h} value={h}>{`${String(h).padStart(2, "0")}:00`}</option>
                ))}
              </Select>
            </div>
          </Field>
          {save.isError && <ErrorNote error={save.error} />}
          {editable && (
            <div>
              <Button type="submit" tone="primary" busy={save.isPending}>
                Save
              </Button>
            </div>
          )}
        </form>
      )}
    </Block>
  );
}

function ContentLinks() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "links"], queryFn: () => api<{ links: Record<string, string> }>("/api/settings/content-products") });
  const products = useQuery({ queryKey: ["products", ""], queryFn: () => api<Product[]>("/api/products") });
  const [rows, setRows] = useState<{ id: string; sku: string }[]>([]);
  useEffect(() => {
    if (remote.data) setRows(Object.entries(remote.data.links).map(([id, sku]) => ({ id, sku })));
  }, [remote.data]);
  const save = useMutation({
    mutationFn: () =>
      api<{ links: Record<string, string> }>("/api/settings/content-products", {
        method: "PUT",
        json: { links: Object.fromEntries(rows.filter((r) => r.id.trim() && r.sku).map((r) => [r.id.trim(), r.sku])) },
      }),
    onSuccess: (d) => {
      qc.setQueryData(["settings", "links"], d);
      toast.show("Saved. Comments on these posts are answered about the linked product.");
    },
  });

  return (
    <Block
      editable={editable}
      title="Posts and ads"
      intro='Link a post, reel or ad to the product it shows, so "How much is this?" gets the right price. The ID is shown in the lead details as "Details" (for example "Instagram comment on post 1790…").'
    >
      {remote.isPending || products.isPending ? (
        <Spinner />
      ) : (
        <>
          {rows.length === 0 && <p className="mb-3 text-sm text-ink-3">No posts linked yet.</p>}
          <div className="flex flex-col gap-2">
            {rows.map((r, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <Input
                  aria-label="Post, reel or ad ID"
                  placeholder="Post, reel or ad ID"
                  value={r.id}
                  onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, id: e.target.value } : x)))}
                  className="h-9 w-56"
                />
                <Select
                  aria-label="Product"
                  value={r.sku}
                  onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, sku: e.target.value } : x)))}
                  className="h-9 min-w-0 flex-1"
                >
                  <option value="">Choose a product</option>
                  {products.data?.map((p) => (
                    <option key={p.sku} value={p.sku}>
                      {p.name}
                    </option>
                  ))}
                </Select>
                <Button tone="ghost" aria-label="Remove link" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))} className="px-2">
                  <Trash2 className="size-4" />
                </Button>
              </div>
            ))}
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button icon={<Plus className="size-4" aria-hidden />} onClick={() => setRows((rs) => [...rs, { id: "", sku: "" }])}>
              Link a post
            </Button>
            <Button tone="primary" busy={save.isPending} onClick={() => save.mutate()}>
              Save links
            </Button>
          </div>
          {save.isError && (
            <div className="mt-3">
              <ErrorNote error={save.error} />
            </div>
          )}
        </>
      )}
    </Block>
  );
}

type Check = { key: string; label: string; status: "ok" | "warn" | "bad" | "off"; detail: string };
type SystemStatus = {
  status: "ok" | "degraded" | "down";
  version: string;
  env: string;
  started_at: string;
  checks: Check[];
  setup: { level: "error" | "warning"; key: string; text: string }[];
  errors: { at: string; where: string; message: string; trace_id: string }[];
};
type MetaEvents = { enabled: boolean; counts_by_status: Record<string, number> };

const META_STATUS: Record<string, string> = {
  sent: "sent",
  logged: "recorded (test mode)",
  queued: "waiting",
  failed: "failed",
  cancelled: "cancelled",
};

const CHECK_COLOR: Record<Check["status"], string> = {
  ok: "var(--ok)",
  warn: "var(--warm)",
  bad: "var(--danger)",
  off: "var(--ink-3)",
};
const CHECK_WORD: Record<Check["status"], string> = { ok: "OK", warn: "Check", bad: "Problem", off: "Off" };

/** Week 11: how the installation is running - every check in plain words, setup warnings, newest errors. */
function System() {
  const { can } = useAuth();
  const [deep, setDeep] = useState(false);
  const status = useQuery({
    queryKey: ["system-status", deep],
    queryFn: () => api<SystemStatus>(`/api/system/status${deep ? "?deep=true" : ""}`),
    enabled: can("system.view"),
    refetchInterval: 30000,
  });
  const meta = useQuery({
    queryKey: ["meta-events"],
    queryFn: () => api<MetaEvents>("/api/meta-events?limit=1"),
    enabled: can("system.view"),
  });
  const s = status.data;
  const metaCounts = Object.entries(meta.data?.counts_by_status ?? {})
    .map(([k, n]) => `${n} ${META_STATUS[k] ?? k}`)
    .join(", ");
  return (
    <Block title="System" intro="How this installation is running. Checked every 30 seconds; admins are alerted about backups, repeated errors and audit-log changes.">
      {!can("system.view") ? (
        <p className="text-sm text-ink-2">Only admins can see this.</p>
      ) : status.isError ? (
        <ErrorNote error={status.error} />
      ) : !s ? (
        <Spinner />
      ) : (
        <div className="flex max-w-3xl flex-col gap-6">
          <p className="text-sm text-ink-2">
            Version {s.version} · started {dateTime(s.started_at)} ·{" "}
            <span className="font-semibold" style={{ color: s.status === "ok" ? "var(--ok-text)" : s.status === "down" ? "var(--danger)" : "var(--warm-text)" }}>
              {s.status === "ok" ? "All working" : s.status === "down" ? "Not working" : "Needs attention"}
            </span>
          </p>
          <ul aria-label="Checks" className="divide-y divide-rule rounded-md border border-rule">
            {s.checks.map((c) => (
              <li key={c.key} data-check={c.key} className="grid grid-cols-[1.25rem_9rem_1fr] items-baseline gap-2 px-3 py-2.5 text-sm sm:grid-cols-[1.25rem_11rem_1fr]">
                <span aria-hidden className="size-2.5 translate-y-[-1px] rounded-full" style={{ background: CHECK_COLOR[c.status] }} />
                <span className="font-medium">
                  {c.label}
                  <span className="sr-only"> - {CHECK_WORD[c.status]}</span>
                </span>
                <span className="min-w-0 break-words text-ink-2">{c.detail}</span>
              </li>
            ))}
            <li className="grid grid-cols-[1.25rem_9rem_1fr] items-baseline gap-2 px-3 py-2.5 text-sm sm:grid-cols-[1.25rem_11rem_1fr]">
              <span />
              <span className="font-medium">Feedback to Meta</span>
              <span className="text-ink-2">{meta.data?.enabled ? `On${metaCounts ? ` - ${metaCounts}` : ""}` : "Off"}</span>
            </li>
          </ul>
          <div>
            <Button busy={status.isFetching && deep} onClick={() => setDeep(true)}>
              {deep ? "Check the AI model again" : "Check the AI model"}
            </Button>
          </div>
          {s.setup.length > 0 && (
            <div>
              <h3 className="text-sm font-semibold">Before real customers use it</h3>
              <p className="mt-1 text-xs text-ink-3">Change these in backend/.env and restart the server.</p>
              <ul aria-label="Setup" className="mt-2 flex flex-col gap-1.5 text-sm">
                {s.setup.map((f) => (
                  <li key={f.key + f.text} className="flex gap-2">
                    <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full" style={{ background: f.level === "error" ? "var(--danger)" : "var(--warm)" }} />
                    <span className="min-w-0 break-words text-ink-2">{f.text}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div>
            <h3 className="text-sm font-semibold">Newest errors</h3>
            {s.errors.length === 0 ? (
              <p className="mt-1 text-sm text-ink-2">None since the server started.</p>
            ) : (
              <ul aria-label="Errors" className="mt-2 flex flex-col gap-2 text-sm">
                {s.errors.map((e, i) => (
                  <li key={i} className="min-w-0 rounded-md bg-sheet-2 px-3 py-2">
                    <p className="text-xs text-ink-3 tabular">
                      {dateTime(e.at)} · {e.where} · trace {e.trace_id}
                    </p>
                    <p className="mt-0.5 break-words text-ink-2">{e.message}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </Block>
  );
}

type Retention = { erase_inactive_after_months: number | null; keep_buyers: boolean; webhook_events_days: number };

/** Week 11: how long customer data is kept (D-061). */
function CustomerData() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "retention"], queryFn: () => api<Retention>("/api/settings/retention") });
  const [form, setForm] = useState<Retention | null>(null);
  useEffect(() => {
    if (remote.data) setForm(remote.data);
  }, [remote.data]);
  const preview = useQuery({
    queryKey: ["retention-preview", form],
    queryFn: () => api<{ customers_to_erase: number; webhook_events_to_delete: number }>("/api/system/retention-preview", { method: "POST", json: form }),
    enabled: !!form && form.erase_inactive_after_months !== 0,
  });
  const save = useMutation({
    mutationFn: () => api<Retention>("/api/settings/retention", { method: "PUT", json: form }),
    onSuccess: (d) => {
      qc.setQueryData(["settings", "retention"], d);
      toast.show("Saved. It applies at the next daily run.");
    },
  });
  const on = form?.erase_inactive_after_months != null;
  return (
    <Block
      editable={editable}
      title="Customer data"
      intro="How long customers' personal data is kept. Erasing works like Erase personal data on a lead: name, number and messages go; the anonymous numbers for Analytics stay. It cannot be undone, and older backups keep the data until they are replaced."
    >
      {!form ? (
        <Spinner />
      ) : (
        <form
          className="flex max-w-xl flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Erase customers with no activity" htmlFor="r-on" hint="No message either way and no change for this long. Off until you decide (ask your lawyer what fits your business).">
            <div className="flex flex-wrap items-center gap-2">
              <Select
                id="r-on"
                value={on ? "on" : "off"}
                onChange={(e) => setForm({ ...form, erase_inactive_after_months: e.target.value === "on" ? 24 : null })}
                className="h-9 w-40"
              >
                <option value="off">Never</option>
                <option value="on">After</option>
              </Select>
              {on && (
                <>
                  <Input
                    aria-label="Months"
                    type="number"
                    min={3}
                    max={120}
                    required
                    value={form.erase_inactive_after_months ?? 24}
                    onChange={(e) => setForm({ ...form, erase_inactive_after_months: Number(e.target.value) })}
                    className="h-9 w-24"
                  />
                  <span className="text-sm text-ink-2">months</span>
                </>
              )}
            </div>
          </Field>
          {on && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={form.keep_buyers} onChange={(e) => setForm({ ...form, keep_buyers: e.target.checked })} />
              Keep customers marked Bought (warranty, repeat orders)
            </label>
          )}
          <Field label="Delete raw copies of what Meta sent after" htmlFor="r-events" hint="The Activity page. Only handled ones; they hold names, numbers and message text.">
            <div className="flex items-center gap-2">
              <Input id="r-events" type="number" min={7} max={3650} required value={form.webhook_events_days} onChange={(e) => setForm({ ...form, webhook_events_days: Number(e.target.value) })} className="h-9 w-24" />
              <span className="text-sm text-ink-2">days</span>
            </div>
          </Field>
          {preview.data && (
            <p className="text-sm text-ink-2" data-testid="retention-preview">
              With these settings the next daily run erases {preview.data.customers_to_erase} customer
              {preview.data.customers_to_erase === 1 ? "" : "s"} and deletes {preview.data.webhook_events_to_delete} raw message
              {preview.data.webhook_events_to_delete === 1 ? "" : "s"}.
            </p>
          )}
          <div>
            <Button tone="primary" type="submit" busy={save.isPending}>
              Save
            </Button>
          </div>
          {save.isError && <ErrorNote error={save.error} />}
        </form>
      )}
    </Block>
  );
}

type BaselineFigures = {
  measured_from: string | null;
  measured_to: string | null;
  first_response_minutes: number | null;
  reply_rate_pct: number | null;
  conversion_pct: number | null;
  cost_per_qualified_lead_inr: number | null;
  leads_per_month: number | null;
  notes: string;
};

const BASELINE_FIELDS: { key: keyof BaselineFigures; label: string; hint: string; max: number }[] = [
  { key: "first_response_minutes", label: "Median first reply (minutes)", hint: "How long a new enquiry usually waited for an answer.", max: 20160 },
  { key: "reply_rate_pct", label: "Leads who reply (%)", hint: "Of the people you contacted, how many answered.", max: 100 },
  { key: "conversion_pct", label: "Leads who buy (%)", hint: "Of all enquiries, how many bought.", max: 100 },
  { key: "cost_per_qualified_lead_inr", label: "Messaging cost per serious lead (₹)", hint: "If you know it.", max: 1000000 },
  { key: "leads_per_month", label: "Leads per month", hint: "Enquiries in a typical month.", max: 1000000 },
];

/** Week 12: the figures from before the lead desk, so Analytics can show what changed (D-068). */
function Baseline() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "baseline"], queryFn: () => api<BaselineFigures>("/api/settings/baseline") });
  const [form, setForm] = useState<BaselineFigures | null>(null);
  useEffect(() => {
    if (remote.data) setForm(remote.data);
  }, [remote.data]);
  const save = useMutation({
    mutationFn: () => api<BaselineFigures>("/api/settings/baseline", { method: "PUT", json: form }),
    onSuccess: (d) => {
      qc.setQueryData(["settings", "baseline"], d);
      qc.invalidateQueries({ queryKey: ["analytics"] });
      toast.show("Saved. Analytics now shows Before and now.");
    },
  });
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  return (
    <Block
      editable={editable}
      title="Before automation"
      intro="What you measured before the lead desk (the proposal's Phase 0). Analytics shows these next to the same figures now. Leave out what you don't know."
    >
      {!form ? (
        <Spinner />
      ) : (
        <form
          className="flex max-w-xl flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <div className="flex flex-wrap gap-4">
            <Field label="Measured from" htmlFor="b-from">
              <Input id="b-from" type="date" value={form.measured_from ?? ""} onChange={(e) => setForm({ ...form, measured_from: e.target.value || null })} className="h-9 w-44" />
            </Field>
            <Field label="to" htmlFor="b-to">
              <Input id="b-to" type="date" value={form.measured_to ?? ""} onChange={(e) => setForm({ ...form, measured_to: e.target.value || null })} className="h-9 w-44" />
            </Field>
          </div>
          {BASELINE_FIELDS.map((f) => (
            <Field key={f.key} label={f.label} htmlFor={`b-${f.key}`} hint={f.hint}>
              <Input
                id={`b-${f.key}`}
                type="number"
                min={0}
                max={f.max}
                step="any"
                value={form[f.key] == null ? "" : String(form[f.key])}
                onChange={(e) => setForm({ ...form, [f.key]: num(e.target.value) })}
                className="h-9 w-36"
              />
            </Field>
          ))}
          <Field label="Notes" htmlFor="b-notes" hint="Where the figures came from, e.g. the September register.">
            <Input id="b-notes" maxLength={1000} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </Field>
          <div>
            <Button tone="primary" type="submit" busy={save.isPending}>
              Save
            </Button>
          </div>
          {save.isError && <ErrorNote error={save.error} />}
        </form>
      )}
    </Block>
  );
}

interface PrivacyContact {
  contact_name: string;
  contact_email: string;
  contact_phone: string;
  postal_address: string;
  extra: string;
}

/** Week 13 (D-074): who people contact about their data; the public notice at /privacy is written
 * from these and the other settings. Paste its address into Meta's lead forms. */
function PrivacySettings() {
  const editable = useAuth().can("settings.manage");
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", "privacy"], queryFn: () => api<PrivacyContact>("/api/settings/privacy") });
  const [form, setForm] = useState<PrivacyContact | null>(null);
  useEffect(() => {
    if (remote.data) setForm(remote.data);
  }, [remote.data]);
  const save = useMutation({
    mutationFn: () => api<PrivacyContact>("/api/settings/privacy", { method: "PUT", json: form }),
    onSuccess: (d) => {
      qc.setQueryData(["settings", "privacy"], d);
      qc.invalidateQueries({ queryKey: ["privacy"] });
      toast.show("Saved. The privacy notice shows the new details.");
    },
  });
  const url = `${window.location.origin}/privacy`;
  const text = (key: keyof PrivacyContact, label: string, hint?: string, type = "text") => (
    <Field label={label} htmlFor={`p-${key}`} hint={hint}>
      <Input id={`p-${key}`} type={type} value={form?.[key] ?? ""} onChange={(e) => form && setForm({ ...form, [key]: e.target.value })} />
    </Field>
  );
  return (
    <Block
      editable={editable}
      title="Privacy notice"
      intro="The notice that tells customers what you keep about them, why, and how to ask for a copy or deletion (India's DPDP Act 2023). It is written from your settings; add who answers privacy questions. Meta's lead forms need its address."
    >
      <p className="mb-5 flex flex-wrap items-center gap-2 text-sm">
        <a href="/privacy" target="_blank" rel="noreferrer" className="font-medium underline">
          {url}
        </a>
        <span className="text-ink-3">- paste this in your lead forms' privacy policy link.</span>
      </p>
      {!form ? (
        <Spinner />
      ) : (
        <form
          className="flex max-w-xl flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          {text("contact_name", "Who answers privacy questions", "Name of the person (or role) responsible, e.g. the owner.")}
          {text("contact_email", "Their email", "Customers write here to ask for a copy, a correction or deletion.", "email")}
          {text("contact_phone", "Their phone (optional)")}
          <Field label="Postal address (optional)" htmlFor="p-postal_address">
            <Textarea id="p-postal_address" rows={2} value={form.postal_address} onChange={(e) => setForm({ ...form, postal_address: e.target.value })} />
          </Field>
          <Field label="Anything else to add (optional)" htmlFor="p-extra" hint="Shown at the end of the notice. Leave a blank line between paragraphs.">
            <Textarea id="p-extra" rows={4} maxLength={4000} value={form.extra} onChange={(e) => setForm({ ...form, extra: e.target.value })} />
          </Field>
          <p className="text-xs text-ink-3">The notice is a starting point written from what Lead desk does; have it checked by your lawyer.</p>
          <div>
            <Button tone="primary" type="submit" busy={save.isPending}>
              Save
            </Button>
          </div>
          {save.isError && <ErrorNote error={save.error} />}
        </form>
      )}
    </Block>
  );
}

type GoLiveItem = { area: string; key: string; label: string; status: "ok" | "warn" | "bad" | "skip"; detail: string; fix: string };
type GoLiveResult = { ready: boolean; checked_at: string; counts: Record<string, number>; items: GoLiveItem[] };

const GO_COLOR: Record<GoLiveItem["status"], string> = { ok: "var(--ok)", warn: "var(--warm)", bad: "var(--danger)", skip: "var(--ink-3)" };
const GO_WORD: Record<GoLiveItem["status"], string> = { ok: "OK", warn: "Look at this", bad: "Fix this", skip: "Not used" };

/** Week 12: is this installation ready for real customers? (D-067; docs/go_live.md) */
function GoLive() {
  const { can } = useAuth();
  const run = useMutation({ mutationFn: () => api<GoLiveResult>("/api/system/golive") });
  const r = run.data;
  const areas = r ? [...new Set(r.items.map((i) => i.area))] : [];
  return (
    <Block
      title="Go-live checklist"
      intro="Checks the real things: your https address from outside, the Meta connection and templates, the AI model's speed, alerts, backups and your business setup. Run it before real customers, and after any change. The guide: docs/go_live.md."
    >
      {!can("system.view") ? (
        <p className="text-sm text-ink-2">Only admins can run it.</p>
      ) : (
        <div className="flex max-w-3xl flex-col gap-5">
          <div>
            <Button tone="primary" busy={run.isPending} onClick={() => run.mutate()}>
              {r ? "Check again" : "Run the checks"}
            </Button>
            {run.isPending && <span className="ml-3 text-sm text-ink-3">Takes a few seconds: it calls Meta and the AI model.</span>}
          </div>
          {run.isError && <ErrorNote error={run.error} />}
          {r && (
            <>
              <p className="text-sm font-semibold" data-testid="golive-verdict" style={{ color: r.ready ? "var(--ok-text)" : "var(--danger)" }}>
                {r.ready ? "Ready for real customers." : `Not ready yet: ${r.counts.bad} to fix.`}{" "}
                <span className="font-normal text-ink-3">
                  {r.counts.ok} OK, {r.counts.warn} to look at, {r.counts.skip} not used.
                </span>
              </p>
              {areas.map((area) => (
                <div key={area}>
                  <h3 className="text-sm font-semibold">{area}</h3>
                  <ul aria-label={area} className="mt-2 divide-y divide-rule rounded-md border border-rule">
                    {r.items
                      .filter((i) => i.area === area)
                      .map((i) => (
                        <li key={i.key} data-item={i.key} className="grid grid-cols-[1.25rem_1fr] gap-2 px-3 py-2.5 text-sm">
                          <span aria-hidden className="mt-1.5 size-2.5 rounded-full" style={{ background: GO_COLOR[i.status] }} />
                          <div className="min-w-0">
                            <p>
                              <span className="font-medium">{i.label}</span>
                              <span className="sr-only"> - {GO_WORD[i.status]}</span>
                              <span className="text-ink-2"> - {i.detail}</span>
                            </p>
                            {i.fix && i.status !== "ok" && <p className="mt-0.5 text-xs text-ink-3">{i.fix}</p>}
                          </div>
                        </li>
                      ))}
                  </ul>
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </Block>
  );
}
