import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { LogOut } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { visibleNav } from "../components/shell";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, Field, Input, PageHeader, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime } from "../lib/format";
import type { AlertKind, AlertPrefs } from "../lib/types";
import { ALERT_KIND_LABEL } from "./SettingsAdmin";

interface TokenResponse {
  access_token: string;
}

/** Current + new password. On success this device keeps working; every other device is signed out. */
function PasswordForm({ submitLabel, onDone }: { submitLabel: string; onDone: () => void }) {
  const { replaceToken } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const change = useMutation({
    mutationFn: () => api<TokenResponse>("/api/auth/password", { method: "POST", json: { current_password: current, new_password: next } }),
    onSuccess: async (r) => {
      await replaceToken(r.access_token);
      onDone();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setMismatch(next !== repeat);
    if (next === repeat) change.mutate();
  };
  return (
    <form onSubmit={submit} className="flex max-w-sm flex-col gap-4">
      <Field label="Current password" htmlFor="pw-current" hint="The temporary one, if an admin gave it to you.">
        <Input id="pw-current" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
      </Field>
      <Field label="New password" htmlFor="pw-new" hint="At least 8 characters. A short sentence is easy to remember.">
        <Input id="pw-new" type="password" autoComplete="new-password" required minLength={8} value={next} onChange={(e) => setNext(e.target.value)} />
      </Field>
      <Field label="New password again" htmlFor="pw-repeat">
        <Input id="pw-repeat" type="password" autoComplete="new-password" required value={repeat} onChange={(e) => setRepeat(e.target.value)} />
      </Field>
      {mismatch && <ErrorNote error={new Error("The two new passwords are not the same.")} />}
      {change.isError && <ErrorNote error={change.error} />}
      <Button type="submit" tone="primary" busy={change.isPending} className="h-10">
        {submitLabel}
      </Button>
    </form>
  );
}

/** Shown instead of the dashboard until someone with a temporary password chooses their own. */
export function ChoosePassword() {
  const { me, signOut } = useAuth();
  const navigate = useNavigate();
  return (
    <div className="flex min-h-full items-center justify-center px-4 py-12">
      <div className="w-full max-w-sm">
        <h1 className="wide text-3xl font-black">Choose your password</h1>
        <p className="mt-2 text-ink-2">
          Welcome{me?.name ? `, ${me.name}` : ""}. You signed in with a temporary password; choose your own to start using Lead desk.
        </p>
        <div className="mt-8">
          <PasswordForm submitLabel="Save and continue" onDone={() => navigate("/leads", { replace: true })} />
        </div>
        <button type="button" onClick={signOut} className="mt-6 text-sm text-ink-3 hover:text-ink">
          Sign out
        </button>
      </div>
    </div>
  );
}

/** On phones the bottom bar has four pages and "You": the other pages are listed here. */
function MorePages() {
  const { can, signOut } = useAuth();
  const more = visibleNav(can).slice(4);
  return (
    <section className="border-b border-rule px-5 py-6 md:hidden">
      <ul className="flex flex-col">
        {more.map((n) => (
          <li key={n.to}>
            <Link to={n.to} className="flex items-center gap-3 border-b border-rule py-3 text-[15px] font-medium">
              <n.icon className="size-[18px] text-ink-2" aria-hidden />
              {n.label}
            </Link>
          </li>
        ))}
      </ul>
      <Button className="mt-4" icon={<LogOut className="size-4" aria-hidden />} onClick={signOut}>
        Sign out
      </Button>
    </section>
  );
}

export function Account() {
  const { me, signOutEverywhere } = useAuth();
  const toast = useToast();
  const [formKey, setFormKey] = useState(0);
  return (
    <div className="h-full overflow-y-auto bg-sheet">
      <PageHeader title="Your account" />
      <MorePages />
      <section className="border-b border-rule px-5 py-8 md:px-8">
        <dl className="grid max-w-md grid-cols-[8rem_1fr] gap-y-1.5 text-sm">
          <dt className="text-ink-3">Name</dt>
          <dd>{me?.name || "-"}</dd>
          <dt className="text-ink-3">Email</dt>
          <dd>{me?.email}</dd>
          <dt className="text-ink-3">Role</dt>
          <dd>{me?.role_label}</dd>
          <dt className="text-ink-3">Business</dt>
          <dd>{me?.business_name || "-"}</dd>
          <dt className="text-ink-3">Last sign-in</dt>
          <dd>{me?.last_login_at ? dateTime(me.last_login_at) : "-"}</dd>
        </dl>
        <p className="mt-3 max-w-prose text-xs text-ink-3">An admin can change your name or role on the Team page.</p>
      </section>
      <MyAlerts />
      <section className="px-5 py-8 md:px-8">
        <h2 className="text-[19px] font-semibold">Change password</h2>
        <p className="mt-1 mb-5 max-w-prose text-sm text-ink-2">You stay signed in here; any other phone or computer is signed out.</p>
        <PasswordForm
          key={formKey}
          submitLabel="Change password"
          onDone={() => {
            toast.show("Password changed.");
            setFormKey((k) => k + 1);
          }}
        />
      </section>
      <section className="border-t border-rule px-5 py-8 md:px-8">
        <h2 className="text-[19px] font-semibold">Lost a phone?</h2>
        <p className="mt-1 max-w-prose text-sm text-ink-2">Sign out on every phone and computer, this one included. Then sign in again here.</p>
        <Button className="mt-4" onClick={() => void signOutEverywhere()}>
          Sign out everywhere
        </Button>
      </section>
    </div>
  );
}

const KINDS: AlertKind[] = ["hot_lead", "handoff", "customer_replied", "message_failed", "lead_assigned"];
type TestResult = { channel: string; result: "sent" | "logged" | "failed" | "off"; error: string | null };
const RESULT: Record<TestResult["result"], string> = { sent: "sent", logged: "written to the server log (test mode)", failed: "failed", off: "off" };

/** Week 9: which alerts reach you by email or Telegram, about the leads you own (admins: and leads nobody owns). */
function MyAlerts() {
  const qc = useQueryClient();
  const toast = useToast();
  const remote = useQuery({ queryKey: ["me", "alerts"], queryFn: () => api<AlertPrefs>("/api/me/alerts") });
  const [v, setV] = useState<AlertPrefs | null>(null);
  useEffect(() => {
    if (remote.data) setV(structuredClone(remote.data));
  }, [remote.data]);
  const save = useMutation({
    mutationFn: (p: AlertPrefs) =>
      api<AlertPrefs>("/api/me/alerts", { method: "PUT", json: { email_on: p.email_on, telegram_chat_id: p.telegram_chat_id, kinds: p.kinds } }),
    onSuccess: (p) => {
      qc.setQueryData(["me", "alerts"], p);
      toast.show("Saved.");
    },
  });
  const test = useMutation({ mutationFn: () => api<TestResult[]>("/api/me/alerts/test", { method: "POST" }) });

  if (!v) return remote.isError ? <ErrorNote error={remote.error} /> : <Spinner />;
  const dirty = JSON.stringify(v) !== JSON.stringify(remote.data);
  const toggle = (k: AlertKind, on: boolean) => setV({ ...v, kinds: on ? [...v.kinds, k] : v.kinds.filter((x) => x !== k) });
  return (
    <section className="border-b border-rule px-5 py-8 md:px-8">
      <h2 className="text-[19px] font-semibold">Your alerts</h2>
      <p className="mt-1 max-w-prose text-sm text-ink-2">
        Alerts about your leads always appear on the Alerts page. Choose which ones also reach you by email or Telegram, so you hear about a hot
        lead away from the desk.
      </p>
      {v.mode === "log" && <p className="mt-2 text-xs text-ink-3">This server is in test mode: alerts are written to its log instead of being sent.</p>}
      <div className="mt-5 flex max-w-md flex-col gap-4">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4" checked={v.email_on} onChange={(e) => setV({ ...v, email_on: e.target.checked })} />
          Email me at <span className="font-medium">{v.email}</span>
        </label>
        <Field
          label="Telegram chat ID"
          htmlFor="tg-chat"
          hint="Start a chat with the shop's alert bot, then ask an admin for your chat ID (or message @userinfobot). Leave empty for no Telegram."
        >
          <Input id="tg-chat" inputMode="numeric" value={v.telegram_chat_id} onChange={(e) => setV({ ...v, telegram_chat_id: e.target.value.trim() })} className="w-56" />
        </Field>
        <fieldset>
          <legend className="text-sm font-medium">Send me</legend>
          <div className="mt-2 flex flex-col gap-2">
            {KINDS.map((k) => (
              <label key={k} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4" checked={v.kinds.includes(k)} onChange={(e) => toggle(k, e.target.checked)} />
                {ALERT_KIND_LABEL[k]}
              </label>
            ))}
          </div>
        </fieldset>
      </div>
      {save.isError && (
        <div className="mt-4">
          <ErrorNote error={save.error} />
        </div>
      )}
      <div className="mt-5 flex flex-wrap gap-2">
        <Button tone="primary" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate(v)}>
          Save alerts
        </Button>
        <Button disabled={dirty} busy={test.isPending} onClick={() => test.mutate()} title={dirty ? "Save first" : undefined}>
          Send me a test
        </Button>
      </div>
      {test.isError && (
        <div className="mt-3">
          <ErrorNote error={test.error} />
        </div>
      )}
      {test.data && (
        <ul className="mt-3 text-sm text-ink-2">
          {test.data.map((r) => (
            <li key={r.channel}>
              {r.channel === "email" ? "Email" : "Telegram"}: <span className={r.result === "failed" ? "text-danger" : ""}>{RESULT[r.result]}</span>
              {r.error && r.result === "failed" ? ` (${r.error})` : ""}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
