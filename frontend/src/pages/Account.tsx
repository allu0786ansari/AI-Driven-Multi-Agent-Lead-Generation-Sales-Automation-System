import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { LogOut } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { visibleNav } from "../components/shell";
import { useToast } from "../components/toasts";
import { EmailField, emailOk } from "../components/email";
import { CurrentPasswordField, NewPasswordFields } from "../components/password";
import { Button, ErrorNote, Field, Input, PageHeader, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { applyTheme, type Theme } from "../lib/theme";
import { Devices, YourData } from "./AccountData";
import { dateTime } from "../lib/format";
import { currentEndpoint, support, turnOn, type PushInfo } from "../lib/push";
import type { AlertKind, AlertPrefs } from "../lib/types";
import { ALERT_KIND_LABEL } from "./SettingsAdmin";

interface TokenResponse {
  access_token: string;
}

/** Current + new password. On success this device keeps working; every other device is signed out.
 * Week 13: the new password follows the server's rules (15+ characters, not your name ...), with a
 * strength meter, Show/Hide and a confirm box; you get an email saying it changed. */
function PasswordForm({ submitLabel, onDone }: { submitLabel: string; onDone: () => void }) {
  const { me, replaceToken } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [valid, setValid] = useState(false);
  const change = useMutation({
    mutationFn: () => api<TokenResponse>("/api/auth/password", { method: "POST", json: { current_password: current, new_password: next } }),
    onSuccess: async (r) => {
      await replaceToken(r.access_token);
      onDone();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (valid) change.mutate();
  };
  return (
    <form onSubmit={submit} className="flex max-w-sm flex-col gap-4" noValidate>
      <CurrentPasswordField id="pw-current" label="Current password" value={current} onChange={setCurrent} />
      <NewPasswordFields
        value={next}
        onChange={setNext}
        confirm={repeat}
        onConfirm={setRepeat}
        context={{ email: me?.email, name: me?.name, business: me?.business_name }}
        onValid={setValid}
      />
      {change.isError && <ErrorNote error={change.error} />}
      <Button type="submit" tone="primary" busy={change.isPending} className="h-10" disabled={!valid || !current}>
        {submitLabel}
      </Button>
    </form>
  );
}

/** Your name, and your email: changing it needs your password and a code from both addresses
 * (Week 13, OWASP without a second factor). An address never confirmed can be confirmed by code. */
function YourDetails() {
  const { me, refreshMe, replaceToken } = useAuth();
  const toast = useToast();
  const [name, setName] = useState(me?.name ?? "");
  const [phone, setPhone] = useState(me?.phone ?? "");
  const [jobTitle, setJobTitle] = useState(me?.job_title ?? "");
  const [changing, setChanging] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [password, setPassword] = useState("");
  const [codeNew, setCodeNew] = useState("");
  const [codeOld, setCodeOld] = useState("");
  const [verifyCode, setVerifyCode] = useState("");
  const [verifySent, setVerifySent] = useState(false);
  useEffect(() => setName(me?.name ?? ""), [me?.name]);
  useEffect(() => setPhone(me?.phone ?? ""), [me?.phone]);
  useEffect(() => setJobTitle(me?.job_title ?? ""), [me?.job_title]);

  // Week 14 (D-076): name, phone and job title together; the theme saves as soon as it is picked.
  const saveProfile = useMutation({
    mutationFn: () => api("/api/auth/me", { method: "PATCH", json: { name, phone, job_title: jobTitle } }),
    onSuccess: async () => {
      await refreshMe();
      toast.show("Saved.");
    },
  });
  const saveTheme = useMutation({
    mutationFn: (theme: Theme) => api("/api/auth/me", { method: "PATCH", json: { theme } }),
    onMutate: (theme) => applyTheme(theme),
    onSuccess: () => refreshMe(),
  });
  const profileDirty =
    name.trim() !== (me?.name ?? "") || phone.trim() !== (me?.phone ?? "") || jobTitle.trim() !== (me?.job_title ?? "");
  const start = useMutation({
    mutationFn: () => api<{ message: string }>("/api/auth/email", { method: "POST", json: { new_email: newEmail, current_password: password } }),
    onSuccess: async (r) => {
      setPassword("");
      await refreshMe();
      toast.show(r.message);
    },
  });
  const confirm = useMutation({
    mutationFn: () => api<TokenResponse>("/api/auth/email/confirm", { method: "POST", json: { code_new: codeNew, code_old: codeOld } }),
    onSuccess: async (r) => {
      await replaceToken(r.access_token);
      setChanging(false);
      setCodeNew("");
      setCodeOld("");
      setNewEmail("");
      toast.show("Email changed.");
    },
  });
  const sendVerify = useMutation({
    mutationFn: () => api<{ message: string }>("/api/auth/email/verify", { method: "POST" }),
    onSuccess: (r) => {
      setVerifySent(true);
      toast.show(r.message);
    },
  });
  const verify = useMutation({
    mutationFn: () => api("/api/auth/email/verify/confirm", { method: "POST", json: { code: verifyCode } }),
    onSuccess: async () => {
      await refreshMe();
      toast.show("Email confirmed.");
    },
  });
  if (!me) return null;
  const codeInput = (id: string, value: string, set: (v: string) => void, label: string) => (
    <Field label={label} htmlFor={id} required>
      <Input
        id={id}
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={9}
        className="w-40 font-mono tracking-[0.3em]"
        value={value}
        onChange={(e) => set(e.target.value)}
      />
    </Field>
  );
  return (
    <section className="border-b border-rule px-5 py-8 md:px-8">
      <h2 className="text-[19px] font-semibold">Your details</h2>
      <form
        className="mt-5 flex max-w-sm flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          saveProfile.mutate();
        }}
      >
        <Field label="Name" htmlFor="my-name" hint="Shown to your team and in the audit log.">
          <Input id="my-name" autoComplete="name" maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Phone" htmlFor="my-phone" hint="Optional. Your admins see it on the Team page, to reach you about a lead.">
          <Input id="my-phone" type="tel" autoComplete="tel" maxLength={30} value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" />
        </Field>
        <Field label="Job title" htmlFor="my-title" hint="Optional, e.g. Sales executive.">
          <Input id="my-title" autoComplete="organization-title" maxLength={80} value={jobTitle} onChange={(e) => setJobTitle(e.target.value)} />
        </Field>
        {saveProfile.isError && <ErrorNote error={saveProfile.error} />}
        <Button type="submit" busy={saveProfile.isPending} disabled={!name.trim() || !profileDirty} className="self-start">
          Save details
        </Button>
      </form>

      <fieldset className="mt-8 max-w-sm">
        <legend className="text-sm font-medium">Theme</legend>
        <div role="radiogroup" aria-label="Theme" className="mt-2 flex w-fit rounded-md border border-rule bg-sheet p-0.5">
          {(
            [
              ["system", "Like this device"],
              ["light", "Light"],
              ["dark", "Dark"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={(me.theme ?? "system") === value}
              onClick={() => saveTheme.mutate(value)}
              className={`rounded px-3 py-1.5 text-sm font-medium ${(me.theme ?? "system") === value ? "bg-ink text-sheet" : "text-ink-2 hover:text-ink"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <p className="mt-1 text-xs text-ink-3">Saved with your account: it follows you to every phone and computer.</p>
        {saveTheme.isError && <ErrorNote error={saveTheme.error} />}
      </fieldset>

      <div className="mt-8 max-w-sm">
        <p className="text-sm font-medium">Email</p>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-[15px]">
          {me.email}
          {me.email_verified ? (
            <span className="rounded bg-cold/10 px-1.5 py-0.5 text-xs text-ink-2">Confirmed</span>
          ) : (
            <span className="rounded bg-warm/15 px-1.5 py-0.5 text-xs text-ink-2">Not confirmed yet</span>
          )}
        </p>
        <p className="mt-1 text-xs text-ink-3">You sign in with it; reset codes and security notices go to it.</p>

        {!me.email_verified ? (
          <div className="mt-4 flex flex-col gap-3 rounded-md border border-rule p-4">
            <p className="text-sm text-ink-2">Confirm that this address reaches you, so you can reset your password if you forget it.</p>
            {verifySent ? (
              <>
                {codeInput("verify-code", verifyCode, setVerifyCode, "Code from the email")}
                {verify.isError && <ErrorNote error={verify.error} />}
                <Button tone="primary" busy={verify.isPending} disabled={verifyCode.replace(/\D/g, "").length !== 6} onClick={() => verify.mutate()} className="self-start">
                  Confirm
                </Button>
              </>
            ) : null}
            {sendVerify.isError && <ErrorNote error={sendVerify.error} />}
            <Button busy={sendVerify.isPending} onClick={() => sendVerify.mutate()} className="self-start">
              {verifySent ? "Send another code" : "Send me a code"}
            </Button>
          </div>
        ) : null}

        {!changing && !me.pending_email ? (
          <Button className="mt-4" onClick={() => setChanging(true)}>
            Change email
          </Button>
        ) : null}
        {changing && !me.pending_email ? (
          <form
            className="mt-4 flex flex-col gap-3 rounded-md border border-rule p-4"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              start.mutate();
            }}
          >
            <EmailField id="new-email" label="New email" value={newEmail} onChange={setNewEmail} />
            <CurrentPasswordField id="email-password" label="Your password" value={password} onChange={setPassword} />
            {start.isError && <ErrorNote error={start.error} />}
            <div className="flex gap-2">
              <Button type="submit" tone="primary" busy={start.isPending} disabled={!emailOk(newEmail) || !password}>
                Send the codes
              </Button>
              <Button type="button" tone="ghost" onClick={() => setChanging(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : null}
        {me.pending_email ? (
          <form
            className="mt-4 flex flex-col gap-3 rounded-md border border-rule p-4"
            onSubmit={(e) => {
              e.preventDefault();
              confirm.mutate();
            }}
          >
            <p className="text-sm text-ink-2">
              To change to <b>{me.pending_email}</b>, enter the code sent to that address and the one sent to <b>{me.email}</b>.
            </p>
            {codeInput("code-new", codeNew, setCodeNew, `Code sent to ${me.pending_email}`)}
            {codeInput("code-old", codeOld, setCodeOld, `Code sent to ${me.email}`)}
            {confirm.isError && <ErrorNote error={confirm.error} />}
            <Button type="submit" tone="primary" busy={confirm.isPending} className="self-start">
              Change my email
            </Button>
          </form>
        ) : null}
      </div>
    </section>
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
          <dt className="text-ink-3">Member since</dt>
          <dd>{me?.created_at ? dateTime(me.created_at) : "-"}</dd>
        </dl>
        <p className="mt-3 max-w-prose text-xs text-ink-3">An admin can change your role on the Team page.</p>
      </section>
      <YourDetails />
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
      <Devices onSignOutEverywhere={() => void signOutEverywhere()} />
      <YourData />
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
      api<AlertPrefs>("/api/me/alerts", { method: "PUT", json: { email_on: p.email_on, push_on: p.push_on, telegram_chat_id: p.telegram_chat_id, kinds: p.kinds } }),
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
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4" checked={v.push_on} onChange={(e) => setV({ ...v, push_on: e.target.checked })} />
          Notifications on my phones and computers (turn them on per device below)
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
            <li key={r.channel + r.result + (r.error ?? "")}>
              {CHANNEL[r.channel] ?? r.channel}: <span className={r.result === "failed" ? "text-danger" : ""}>{RESULT[r.result]}</span>
              {r.error && r.result === "failed" ? ` (${r.error})` : ""}
            </li>
          ))}
        </ul>
      )}
      <ThisDevice />
    </section>
  );
}

const CHANNEL: Record<string, string> = { email: "Email", telegram: "Telegram", push: "Notification" };

/** Week 12: notifications on this phone or computer, and the list of your devices. */
function ThisDevice() {
  const qc = useQueryClient();
  const toast = useToast();
  const info = useQuery({ queryKey: ["me", "push"], queryFn: () => api<PushInfo>("/api/me/push") });
  const here = useQuery({ queryKey: ["me", "push", "here"], queryFn: currentEndpoint });
  const on = useMutation({
    mutationFn: () => turnOn(info.data!.public_key),
    onSuccess: (d) => {
      qc.setQueryData(["me", "push"], d);
      qc.invalidateQueries({ queryKey: ["me", "push", "here"] });
      toast.show("Notifications are on for this device.");
    },
  });
  const off = useMutation({
    mutationFn: async (id: string) => {
      const d = await api<PushInfo>(`/api/me/push/${id}`, { method: "DELETE" });
      return d;
    },
    onSuccess: (d) => {
      qc.setQueryData(["me", "push"], d);
      qc.invalidateQueries({ queryKey: ["me", "push", "here"] });
    },
  });
  const state = support();
  const devices = info.data?.devices ?? [];
  return (
    <div className="mt-8 max-w-xl">
      <h3 className="text-sm font-semibold">Notifications on this device</h3>
      {state === "needs-install" ? (
        <p className="mt-1 text-sm text-ink-2">
          On iPhone: tap Share, then <span className="font-medium">Add to Home Screen</span>, open Lead desk from there, and come back to this
          page.
        </p>
      ) : state === "unsupported" ? (
        <p className="mt-1 text-sm text-ink-2">This browser can't show notifications. Chrome, Edge, Firefox or Samsung Internet can.</p>
      ) : state === "blocked" ? (
        <p className="mt-1 text-sm text-ink-2">Notifications are blocked for this site. Allow them in the browser's site settings, then reload.</p>
      ) : (
        <>
          <p className="mt-1 text-sm text-ink-2">
            Your alerts pop up on this phone or computer, even when the dashboard is closed. Tap one to open the lead.
          </p>
          <Button className="mt-3" disabled={!info.data || !!here.data} busy={on.isPending} onClick={() => on.mutate()}>
            {here.data ? "On for this device" : "Turn on for this device"}
          </Button>
        </>
      )}
      {on.isError && (
        <div className="mt-3">
          <ErrorNote error={on.error} />
        </div>
      )}
      {devices.length > 0 && (
        <ul aria-label="Your devices" className="mt-4 divide-y divide-rule rounded-md border border-rule text-sm">
          {devices.map((d) => (
            <li key={d.subscription_id} className="flex items-center justify-between gap-3 px-3 py-2">
              <span className="min-w-0">
                <span className="font-medium">{d.label || "A device"}</span>
                <span className="block text-xs text-ink-3">
                  {d.last_error ? <span className="text-danger">{d.last_error}</span> : d.last_ok_at ? `Last alert ${dateTime(d.last_ok_at)}` : `Added ${dateTime(d.created_at)}`}
                </span>
              </span>
              <Button busy={off.isPending && off.variables === d.subscription_id} onClick={() => off.mutate(d.subscription_id)}>
                Turn off
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
