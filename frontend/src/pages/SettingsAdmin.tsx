import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, Field, Input, ScrollX, Select, Spinner, Textarea } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import type {
  AlertKind,
  AlertPrefs,
  AlertRoutingSettings,
  BusinessProfileSettings,
  MessagingSettings,
  RateCard,
  TemplateListSettings,
  TemplatesResponse,
} from "../lib/types";
import { Block } from "./Settings";
import type { Member } from "./Team";

/** Load one settings section, edit a local copy, save the whole section (Week 9: /api/settings/<slug>). */
function useSection<T>(slug: string, savedText: string, onSaved?: () => void) {
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["settings", slug], queryFn: () => api<T>(`/api/settings/${slug}`) });
  const [value, setValue] = useState<T | null>(null);
  useEffect(() => {
    if (remote.data) setValue(structuredClone(remote.data));
  }, [remote.data]);
  const save = useMutation({
    mutationFn: (v: T) => api<T>(`/api/settings/${slug}`, { method: "PUT", json: v }),
    onSuccess: (v) => {
      qc.setQueryData(["settings", slug], v);
      qc.invalidateQueries({ queryKey: ["templates"] });
      onSaved?.();
      toast.show(savedText);
    },
  });
  const dirty = value !== null && JSON.stringify(value) !== JSON.stringify(remote.data);
  return { remote, value, setValue, save, dirty, editable: useAuth().can("settings.manage") };
}

function SaveRow({ label, dirty, busy, onSave, error }: { label: string; dirty: boolean; busy: boolean; onSave: () => void; error: unknown }) {
  return (
    <>
      {error ? (
        <div className="mt-4">
          <ErrorNote error={error} />
        </div>
      ) : null}
      <div className="mt-5">
        <Button tone="primary" disabled={!dirty} busy={busy} onClick={onSave}>
          {label}
        </Button>
      </div>
    </>
  );
}

function Loading({ remote }: { remote: { isError: boolean; error: unknown } }) {
  return remote.isError ? (
    <div className="p-6">
      <ErrorNote error={remote.error} />
    </div>
  ) : (
    <Spinner />
  );
}

// ------------------------------------------------------------------ business

export function BusinessProfile() {
  const { refreshMe } = useAuth();
  const s = useSection<BusinessProfileSettings>("business", "Saved. The assistant uses the new name from the next message.", () => void refreshMe());
  if (!s.value) return <Loading remote={s.remote} />;
  const v = s.value;
  return (
    <Block
      editable={s.editable}
      title="Business"
      intro="The name the assistant gives when it introduces itself and when it sorts comments. Shown to your team at the top of the dashboard."
    >
      <div className="flex max-w-md flex-col gap-4">
        <Field label="Business name" htmlFor="b-name">
          <Input id="b-name" value={v.business_name} maxLength={255} onChange={(e) => s.setValue({ ...v, business_name: e.target.value })} />
        </Field>
        <Field label="What you sell" htmlFor="b-cat" hint="A few words, e.g. Kitchen appliances.">
          <Input id="b-cat" value={v.product_category} maxLength={255} onChange={(e) => s.setValue({ ...v, product_category: e.target.value })} />
        </Field>
      </div>
      <SaveRow label="Save business" dirty={s.dirty} busy={s.save.isPending} onSave={() => s.save.mutate(v)} error={s.save.error} />
    </Block>
  );
}

// ----------------------------------------------------------------- messaging

export function Messaging() {
  const s = useSection<MessagingSettings>("messaging", "Saved. Applies to the next message.");
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => api<TemplatesResponse>("/api/templates") });
  if (!s.value) return <Loading remote={s.remote} />;
  const v = s.value;
  const set = (patch: Partial<MessagingSettings>) => s.setValue({ ...v, ...patch });
  const names = [...new Set([...(templates.data?.templates ?? []).map((t) => t.name), v.lead_form_template])];
  return (
    <Block
      editable={s.editable}
      title="Replies, lead forms and comments"
      intro="How the assistant writes, what a new lead from a form receives, and what happens under your posts. Until you save, these come from the server's .env file."
    >
      <h3 className="text-sm font-semibold">Replies</h3>
      <div className="mt-3 flex max-w-md flex-col gap-4">
        <Field label="Longest reply (words)" htmlFor="m-words" hint="Shorter replies are cheaper on WhatsApp and easier to read on a phone. 30-300.">
          <Input id="m-words" type="number" min={30} max={300} value={v.reply_max_words} onChange={(e) => set({ reply_max_words: Number(e.target.value) })} className="w-28" />
        </Field>
        <Field label="Template language" htmlFor="m-lang" hint="The language code of your approved templates, e.g. en, hi, ta, en_US.">
          <Input id="m-lang" value={v.template_language} onChange={(e) => set({ template_language: e.target.value.trim() })} className="w-28" />
        </Field>
      </div>

      <h3 className="mt-8 text-sm font-semibold">Lead forms</h3>
      <div className="mt-3 flex max-w-xl flex-col gap-4">
        <Field label="First message to a new lead" htmlFor="m-welcome" hint="An approved template with 2 values: the first name and the product.">
          <Select id="m-welcome" value={v.lead_form_template} onChange={(e) => set({ lead_form_template: e.target.value })}>
            {names.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Opt-in question's field name" htmlFor="m-optin" hint="As in your lead form in Ads Manager.">
            <Input id="m-optin" value={v.lead_form_optin_field} onChange={(e) => set({ lead_form_optin_field: e.target.value })} />
          </Field>
          <Field label="Product question's field name" htmlFor="m-prod">
            <Input id="m-prod" value={v.lead_form_product_field} onChange={(e) => set({ lead_form_product_field: e.target.value })} />
          </Field>
        </div>
        <Field label="Opt-in wording on the form" htmlFor="m-wording" hint="Word for word as the customer sees it; it is kept with every opt-in as proof of consent.">
          <Textarea id="m-wording" rows={3} value={v.lead_form_optin_wording} onChange={(e) => set({ lead_form_optin_wording: e.target.value })} />
        </Field>
      </div>

      <h3 className="mt-8 text-sm font-semibold">Comments</h3>
      <div className="mt-3 flex max-w-xl flex-col gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4" checked={v.comment_public_reply} onChange={(e) => set({ comment_public_reply: e.target.checked })} />
          Also reply publicly under the comment
        </label>
        {v.comment_public_reply && (
          <Field label="Public reply" htmlFor="m-public">
            <Input id="m-public" value={v.comment_public_reply_text} maxLength={300} onChange={(e) => set({ comment_public_reply_text: e.target.value })} />
          </Field>
        )}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4" checked={v.comment_hide_spam} onChange={(e) => set({ comment_hide_spam: e.target.checked })} />
          Hide spam comments (links, "buy followers" and the like)
        </label>
      </div>
      <SaveRow label="Save replies and comments" dirty={s.dirty} busy={s.save.isPending} onSave={() => s.save.mutate(v)} error={s.save.error} />
    </Block>
  );
}

// ----------------------------------------------------------------- templates

const STATUS_TONE: Record<string, string> = { APPROVED: "text-ok", PENDING: "text-warm", REJECTED: "text-danger", PAUSED: "text-danger" };

export function Templates() {
  const check = useQuery({ queryKey: ["templates"], queryFn: () => api<TemplatesResponse>("/api/templates") });
  const s = useSection<TemplateListSettings>("templates", "Saved.");
  const problems = check.data?.problems ?? [];
  return (
    <>
      <Block
        title="WhatsApp templates in use"
        intro={
          check.data?.source === "meta"
            ? "Your approved templates, read from WhatsApp Manager just now, and where each one is used."
            : "The templates this system sends and where each is used. Connected to WhatsApp (live mode), approval status comes from WhatsApp Manager."
        }
      >
        {check.isPending ? (
          <Spinner />
        ) : check.isError ? (
          <ErrorNote error={check.error} />
        ) : (
          <>
            {check.data.error && <p className="mb-3 text-sm text-danger">Couldn't read WhatsApp Manager: {check.data.error}</p>}
            {problems.length > 0 ? (
              <div role="alert" className="mb-5 rounded-md border border-danger/40 bg-danger/5 p-3 text-sm">
                <p className="flex items-center gap-2 font-semibold text-danger">
                  <AlertTriangle className="size-4" aria-hidden /> Messages using these will fail
                </p>
                <ul className="mt-2 list-disc pl-5">
                  {problems.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="mb-4 text-sm text-ok">Every template in use is listed with the right number of values.</p>
            )}
            <ScrollX label="Templates">
              <table className="w-full min-w-[34rem] text-left text-sm">
                <thead className="text-xs text-ink-3">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Name</th>
                    <th className="py-2 pr-3 font-medium">Values</th>
                    <th className="py-2 pr-3 font-medium">Used for</th>
                    <th className="py-2 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {check.data.templates.map((t) => (
                    <tr key={`${t.name}-${t.language}`} className="border-t border-rule align-top">
                      <td className="py-2 pr-3">
                        <span className="font-medium">{t.name}</span> <span className="text-xs text-ink-3">{t.language}</span>
                        {t.body && <p className="mt-0.5 max-w-sm text-xs text-ink-2">{t.body}</p>}
                      </td>
                      <td className="tabular py-2 pr-3">{t.param_count}</td>
                      <td className="py-2 pr-3 text-ink-2">{t.used_for?.length ? t.used_for.join(", ") : <span className="text-ink-3">Not used</span>}</td>
                      <td className={`py-2 ${STATUS_TONE[t.status] ?? "text-ink-3"}`}>{t.status === "not checked" ? "Not checked" : t.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </ScrollX>
          </>
        )}
      </Block>
      {s.value ? <TemplateList s={s} live={check.data?.source === "meta"} /> : <Loading remote={s.remote} />}
    </>
  );
}

function TemplateList({ s, live }: { s: ReturnType<typeof useSection<TemplateListSettings>>; live: boolean }) {
  const v = s.value!;
  const setRow = (i: number, patch: Partial<TemplateListSettings["templates"][number]>) =>
    s.setValue({ templates: v.templates.map((t, j) => (j === i ? { ...t, ...patch } : t)) });
  return (
    <Block
      editable={s.editable}
      title="Your template list"
      intro={`Copy each template here exactly as you submitted it in WhatsApp Manager, with its {{1}}, {{2}} values.${live ? " While connected to WhatsApp, the list above comes from Meta instead; this one is used when you aren't." : " The check above uses this list."} Meta approves templates; adding one here doesn't submit it.`}
    >
      <div className="flex flex-col gap-4">
        {v.templates.map((t, i) => (
          <div key={i} className="rounded-md border border-rule p-3">
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Name" htmlFor={`t-name-${i}`}>
                <Input id={`t-name-${i}`} value={t.name} onChange={(e) => setRow(i, { name: e.target.value.trim() })} className="h-9 w-56" />
              </Field>
              <Field label="Language" htmlFor={`t-lang-${i}`}>
                <Input id={`t-lang-${i}`} value={t.language} onChange={(e) => setRow(i, { language: e.target.value.trim() })} className="h-9 w-20" />
              </Field>
              <Field label="Category" htmlFor={`t-cat-${i}`}>
                <Select id={`t-cat-${i}`} value={t.category} onChange={(e) => setRow(i, { category: e.target.value as "marketing" | "utility" })} className="h-9">
                  <option value="marketing">Marketing</option>
                  <option value="utility">Utility</option>
                </Select>
              </Field>
              <Button tone="ghost" aria-label={`Remove ${t.name || "template"}`} className="mb-0.5 px-2" onClick={() => s.setValue({ templates: v.templates.filter((_, j) => j !== i) })}>
                <Trash2 className="size-4" />
              </Button>
            </div>
            <div className="mt-2">
              <Textarea aria-label={`Text of ${t.name || "template"}`} rows={2} value={t.body} onChange={(e) => setRow(i, { body: e.target.value })} />
            </div>
          </div>
        ))}
      </div>
      <div className="mt-3">
        <Button icon={<Plus className="size-4" aria-hidden />} onClick={() => s.setValue({ templates: [...v.templates, { name: "", language: "en", category: "marketing", body: "" }] })}>
          Add a template
        </Button>
      </div>
      <SaveRow label="Save template list" dirty={s.dirty} busy={s.save.isPending} onSave={() => s.save.mutate(v)} error={s.save.error} />
    </Block>
  );
}

// --------------------------------------------------------------------- rates

const RATE_LABEL: { key: "marketing" | "utility" | "service"; label: string; hint: string }[] = [
  { key: "marketing", label: "Marketing template", hint: "Lead-form welcome, follow-ups." },
  { key: "utility", label: "Utility template", hint: "Order and account updates." },
  { key: "service", label: "Reply in the 24-hour window", hint: "Every assistant or team reply outside the free window." },
];

export function Rates() {
  const s = useSection<RateCard>("rates", "Saved. Messages from now on use the new prices; earlier ones keep theirs.");
  if (!s.value) return <Loading remote={s.remote} />;
  const v = s.value;
  return (
    <Block
      editable={s.editable}
      title="WhatsApp message prices"
      intro="What Meta charges per delivered message, in rupees before tax. Each message's cost is worked out with these when it is sent; replies inside the 72-hour window opened by a Click-to-WhatsApp ad are free. Check them against Meta's rate card and your invoice."
    >
      <div className="flex max-w-md flex-col gap-4">
        {RATE_LABEL.map((r) => (
          <Field key={r.key} label={`${r.label} (₹)`} htmlFor={`rate-${r.key}`} hint={r.hint}>
            <Input id={`rate-${r.key}`} type="number" min={0} max={100} step="0.0001" value={v[r.key]} onChange={(e) => s.setValue({ ...v, [r.key]: e.target.value })} className="w-32" />
          </Field>
        ))}
        <Field label="Note" htmlFor="rate-note" hint='Where the prices come from, e.g. "Meta rate card, India, 1 Oct 2026".'>
          <Input id="rate-note" value={v.note} maxLength={200} onChange={(e) => s.setValue({ ...v, note: e.target.value })} />
        </Field>
      </div>
      <SaveRow label="Save prices" dirty={s.dirty} busy={s.save.isPending} onSave={() => s.save.mutate(v)} error={s.save.error} />
    </Block>
  );
}

// -------------------------------------------------------------------- alerts

export const ALERT_KIND_LABEL: Record<AlertKind, string> = {
  hot_lead: "A lead turns hot",
  handoff: "The assistant hands a conversation to a person",
  customer_replied: "A customer writes while a person is handling them",
  message_failed: "A message could not be delivered",
  lead_assigned: "A lead is given to someone",
};

const SHOP: Record<AlertRoutingSettings["shop_address"], string> = {
  all: "Every alert",
  unowned: "Only alerts about leads nobody owns",
  off: "Nothing",
};

export function AlertRouting() {
  const s = useSection<AlertRoutingSettings>("alerts", "Saved. Applies to the next alert.");
  const team = useQuery({ queryKey: ["team"], queryFn: () => api<Member[]>("/api/team") });
  const mine = useQuery({ queryKey: ["me", "alerts"], queryFn: () => api<AlertPrefs>("/api/me/alerts") });
  if (!s.value) return <Loading remote={s.remote} />;
  const v = s.value;
  const copy = (kind: AlertKind, on: boolean) =>
    s.setValue({ ...v, admins_copy: on ? [...v.admins_copy, kind] : v.admins_copy.filter((k) => k !== kind) });
  const active = (team.data ?? []).filter((m) => m.is_active);
  return (
    <Block
      editable={s.editable}
      title="Who gets alerts"
      intro="Everyone sees alerts about their own leads on the Alerts page. By email or Telegram: an alert about a lead goes to its owner; one about a lead nobody owns goes to every admin. Each person chooses which alerts they want on their own page (You)."
    >
      {mine.data?.mode === "log" && (
        <p className="mb-5 rounded-md bg-sheet-2 p-3 text-sm text-ink-2">
          Alerts are in test mode on this server (ALERTS_MODE=log): they are written to the server log, not sent. The Alerts page shows who would get each one.
        </p>
      )}
      <h3 className="text-sm font-semibold">Also send to the admins when someone owns the lead</h3>
      <div className="mt-2 flex flex-col gap-2">
        {(["hot_lead", "handoff", "customer_replied", "message_failed"] as AlertKind[]).map((k) => (
          <label key={k} className="flex items-center gap-2 text-sm">
            <input type="checkbox" className="size-4" checked={v.admins_copy.includes(k)} onChange={(e) => copy(k, e.target.checked)} />
            {ALERT_KIND_LABEL[k]}
          </label>
        ))}
      </div>
      <div className="mt-6 max-w-md">
        <Field label="The shop's own address" htmlFor="a-shop" hint="ALERT_EMAIL_TO and TELEGRAM_CHAT_ID in the server's .env, if set. Never gets 'a lead is given to someone'.">
          <Select id="a-shop" value={v.shop_address} onChange={(e) => s.setValue({ ...v, shop_address: e.target.value as AlertRoutingSettings["shop_address"] })}>
            {Object.entries(SHOP).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <SaveRow label="Save alert routing" dirty={s.dirty} busy={s.save.isPending} onSave={() => s.save.mutate(v)} error={s.save.error} />

      <h3 className="mt-8 text-sm font-semibold">How each person gets alerts</h3>
      {team.isPending ? (
        <Spinner />
      ) : (
        <ul className="mt-2 max-w-md divide-y divide-rule text-sm">
          {active.map((m) => (
            <li key={m.user_id} className="flex justify-between gap-3 py-2">
              <span>
                {m.name || m.email} <span className="text-ink-3">{m.role_label}</span>
              </span>
              <span className="text-ink-2">{m.alert_channels?.length ? m.alert_channels.map((c) => (c === "email" ? "Email" : "Telegram")).join(" and ") : "Dashboard only"}</span>
            </li>
          ))}
        </ul>
      )}
    </Block>
  );
}
