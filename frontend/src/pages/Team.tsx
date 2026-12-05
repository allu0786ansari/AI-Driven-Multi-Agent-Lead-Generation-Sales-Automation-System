import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Check, Copy, KeyRound, Plus, UserRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { EmailField, emailOk } from "../components/email";
import { useToast } from "../components/toasts";
import { Button, Empty, ErrorNote, Field, Input, PageHeader, ScrollX, Select, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { clockTime, dateTime, shortTime } from "../lib/format";
import { SessionRow, type SessionInfo } from "./AccountData";

export type Role = "admin" | "salesperson";

export interface Member {
  user_id: string;
  email: string;
  name: string;
  role: Role;
  role_label: string;
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
  last_login_at: string | null;
  is_you: boolean;
  referral_code: string | null;
  max_open_leads: number | null;
  open_leads: number;
  // Week 9
  locked_until?: string | null;
  failed_sign_ins?: number;
  alert_channels?: string[];
  // Week 13
  invited?: boolean; // no password yet: waiting for them to accept the email invitation
  invite_expires_at?: string | null;
  email_verified?: boolean;
  // Week 14
  phone?: string | null;
  job_title?: string | null;
  active_sessions?: number;
  last_active_at?: string | null;
}

interface Credentials {
  member: Member;
  temporary_password: string | null;
  invited?: boolean;
  emailed?: boolean;
}

interface EmailOptions {
  can_email: boolean;
  live: boolean;
  test_mailbox: boolean;
}

/** Whether invitations and reset codes can reach people (Week 13). */
function useEmailOptions() {
  return useQuery({ queryKey: ["team-email"], queryFn: () => api<EmailOptions>("/api/team/email"), staleTime: 60_000 });
}

function inviteText(m: Member): string {
  if (!m.invite_expires_at) return "Invitation expired - send it again";
  const hours = Math.round((new Date(m.invite_expires_at).getTime() - Date.now()) / 3600_000);
  return hours >= 24 ? `Invited · link works ${Math.round(hours / 24)} more day${hours >= 36 ? "s" : ""}` : `Invited · link works ${Math.max(hours, 1)} more hour${hours > 1 ? "s" : ""}`;
}

export const ROLE_HELP: Record<Role, string> = {
  admin: "Everything: gives out leads, team, settings, products, costs, everyone's performance. Admins don't own leads or earn credits.",
  salesperson: "Their own leads and conversations, their own performance and credits, their own WhatsApp link, products to read.",
};

/** A salesperson's open-lead limit: their own, or the business default (Settings). */
function LimitEditor({ m }: { m: Member }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(String(m.max_open_leads ?? ""));
  const save = useMutation({
    mutationFn: (limit: number | null) => api<Member>(`/api/team/${m.user_id}`, { method: "PATCH", json: { max_open_leads: limit } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["team"] });
      qc.invalidateQueries({ queryKey: ["assignees"] });
      setEditing(false);
      toast.show("Limit saved.");
    },
    onError: (e: Error) => toast.show(e.message, { tone: "error" }),
  });
  if (!editing) {
    return (
      <button type="button" className="inline-flex min-h-6 items-center text-left text-xs text-ink-3 hover:text-ink" onClick={() => setEditing(true)}>
        {m.open_leads} open · limit {m.max_open_leads ?? "default"} <span className="underline">change</span>
      </button>
    );
  }
  return (
    <form
      className="flex items-center gap-1"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(value.trim() ? Number(value) : null);
      }}
    >
      <Input aria-label={`Open-lead limit of ${m.name || m.email}`} type="number" min={1} max={500} placeholder="default" value={value} onChange={(e) => setValue(e.target.value)} className="h-7 w-20 text-xs" />
      <Button type="submit" className="h-7 px-2 text-xs" busy={save.isPending}>
        Save
      </Button>
    </form>
  );
}

/** The temporary password, shown once, with a copy button. */
function NewPassword({ creds, onClose }: { creds: Credentials; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const who = creds.member.name || creds.member.email;
  if (!creds.temporary_password) {
    // Week 13: nothing secret passes through the admin - an email is on its way
    return (
      <div role="status" className="mx-5 mt-5 max-w-xl rounded-md border border-ok/40 bg-ok/5 p-4 md:mx-8">
        <p className="font-semibold">{creds.invited ? `Invitation sent to ${creds.member.email}` : `Reset code sent to ${creds.member.email}`}</p>
        <p className="mt-2 text-sm text-ink-2">
          {creds.invited
            ? `${who} gets an email with a link to choose their own password. The link works once, for 72 hours; you can send it again from this page.`
            : `${who} gets a 6-digit code by email (valid 15 minutes) and chooses a new password on the sign-in page under "Forgot your password?".`}
        </p>
        <Button className="mt-3" onClick={onClose}>
          Done
        </Button>
      </div>
    );
  }
  const temporary = creds.temporary_password;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(temporary);
      setCopied(true);
    } catch {
      /* clipboard blocked: the password is on screen to copy by hand */
    }
  };
  return (
    <div role="status" className="mx-5 mt-5 max-w-xl rounded-md border border-ok/40 bg-ok/5 p-4 md:mx-8">
      <p className="font-semibold">Give these to {who}</p>
      <dl className="mt-3 grid grid-cols-[9rem_1fr] items-center gap-y-2 text-sm">
        <dt className="text-ink-3">Email</dt>
        <dd>{creds.member.email}</dd>
        <dt className="text-ink-3">Temporary password</dt>
        <dd className="flex items-center gap-2">
          <code className="tabular rounded bg-sheet-2 px-2 py-1 text-[15px] font-semibold tracking-wide" data-testid="temporary-password">
            {creds.temporary_password}
          </code>
          <Button tone="ghost" onClick={copy} className="px-2" aria-label="Copy password">
            {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
          </Button>
        </dd>
      </dl>
      <p className="mt-3 text-xs text-ink-2">
        They choose their own password the first time they sign in. This one is not shown again - if it is lost, reset it.
      </p>
      <Button className="mt-3" onClick={onClose}>
        Done
      </Button>
    </div>
  );
}

function AddPerson({ onAdded, onCancel }: { onAdded: (c: Credentials) => void; onCancel: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<Role>("salesperson");
  const options = useEmailOptions();
  const canEmail = options.data?.can_email ?? false;
  const [method, setMethod] = useState<"invite" | "password" | null>(null);
  const chosen = method ?? (canEmail ? "invite" : "password");
  const add = useMutation({
    mutationFn: () => api<Credentials>("/api/team", { method: "POST", json: { email, name, role, method: chosen } }),
    onSuccess: onAdded,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };
  return (
    <form onSubmit={submit} className="mx-5 mt-5 flex max-w-xl flex-col gap-4 rounded-md border border-rule p-4 md:mx-8" aria-label="Add a person">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" htmlFor="m-name">
          <Input id="m-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Ravi Kumar" />
        </Field>
        <EmailField id="m-email" value={email} onChange={setEmail} autoComplete="off" />
      </div>
      <Field label="Role" htmlFor="m-role" hint={ROLE_HELP[role]}>
        <Select id="m-role" value={role} onChange={(e) => setRole(e.target.value as Role)} className="w-48">
          <option value="salesperson">Salesperson</option>
          <option value="admin">Admin</option>
        </Select>
      </Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium">How they get in</legend>
        <label className={`flex items-start gap-2 text-sm ${canEmail ? "" : "text-ink-3"}`}>
          <input type="radio" name="m-method" className="mt-1" checked={chosen === "invite"} disabled={!canEmail} onChange={() => setMethod("invite")} />
          <span>
            Send an invitation email <span className="text-ink-3">- they choose their own password from a link (recommended)</span>
            {!canEmail && options.data ? <span className="block text-xs">Email is not set up on the server yet (SMTP_HOST).</span> : null}
          </span>
        </label>
        <label className="flex items-start gap-2 text-sm">
          <input type="radio" name="m-method" className="mt-1" checked={chosen === "password"} onChange={() => setMethod("password")} />
          <span>
            Make a temporary password <span className="text-ink-3">- you give it to them; they change it at first sign-in</span>
          </span>
        </label>
      </fieldset>
      {add.isError && <ErrorNote error={add.error} />}
      <div className="flex gap-2">
        <Button type="submit" tone="primary" busy={add.isPending} disabled={!emailOk(email)}>
          {chosen === "invite" ? "Add and send invitation" : "Add and make a password"}
        </Button>
        <Button tone="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function MemberRow({ m, onCredentials }: { m: Member; onCredentials: (c: Credentials) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const done = () => {
    qc.invalidateQueries({ queryKey: ["team"] });
    qc.invalidateQueries({ queryKey: ["assignees"] }); // role / active changes who can be given leads
  };
  const fail = (e: Error) => toast.show(e.message, { tone: "error" });
  const patch = useMutation({
    mutationFn: (body: Partial<Pick<Member, "role" | "is_active">>) => api<Member>(`/api/team/${m.user_id}`, { method: "PATCH", json: body }),
    onSuccess: (u, body) => {
      done();
      if (body.is_active === false) toast.show(`${u.name || u.email} can no longer sign in.`);
      else if (body.is_active === true) toast.show(`${u.name || u.email} can sign in again.`);
      else toast.show(`${u.name || u.email} is now ${u.role_label === "Admin" ? "an admin" : "a salesperson"}.`);
    },
    onError: fail,
  });
  const reset = useMutation({
    mutationFn: (method: "email" | "password") =>
      api<Credentials>(`/api/team/${m.user_id}/reset-password`, { method: "POST", json: { method } }),
    onSuccess: (c) => {
      done();
      onCredentials(c);
    },
    onError: fail,
  });
  const who = m.name || m.email;
  const canEmail = useEmailOptions().data?.can_email ?? false;
  const resend = useMutation({
    mutationFn: () => api<Member>(`/api/team/${m.user_id}/invite`, { method: "POST" }),
    onSuccess: () => {
      done();
      toast.show(`Invitation sent to ${m.email} again. The old link no longer works.`);
    },
    onError: fail,
  });
  const cancel = useMutation({
    mutationFn: () => api<Member>(`/api/team/${m.user_id}/invite`, { method: "DELETE" }),
    onSuccess: () => {
      done();
      toast.show(`${who}'s invitation link no longer works.`);
    },
    onError: fail,
  });
  const [editingEmail, setEditingEmail] = useState(false);
  const [newEmail, setNewEmail] = useState(m.email);
  const changeEmail = useMutation({
    mutationFn: () => api<Member>(`/api/team/${m.user_id}`, { method: "PATCH", json: { email: newEmail } }),
    onSuccess: (u) => {
      done();
      setEditingEmail(false);
      toast.show(`${u.name || u.email} now signs in with ${u.email}. Both addresses were told.`);
    },
    onError: fail,
  });
  const unlock = useMutation({
    mutationFn: () => api<Member>(`/api/team/${m.user_id}/unlock`, { method: "POST" }),
    onSuccess: () => {
      done();
      toast.show(`${who} can sign in again.`);
    },
    onError: fail,
  });
  // Week 14 (D-078): this person's signed-in devices, and signing them out.
  const [showDevices, setShowDevices] = useState(false);
  const devices = useQuery({
    queryKey: ["team-sessions", m.user_id],
    queryFn: () => api<SessionInfo[]>(`/api/team/${m.user_id}/sessions`),
    enabled: showDevices,
  });
  const endOne = useMutation({
    mutationFn: (id: string) => api(`/api/team/${m.user_id}/sessions/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["team-sessions", m.user_id] });
      done();
      toast.show(`${who} was signed out on that device.`);
    },
    onError: fail,
  });
  const endAll = useMutation({
    mutationFn: () => api<{ ended: number }>(`/api/team/${m.user_id}/sessions`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["team-sessions", m.user_id] });
      done();
      toast.show(`${who} was signed out on every device.`);
    },
    onError: fail,
  });
  // Week 14 (D-077): deleting an account (the person's leads go back to the queue).
  const remove = useMutation({
    mutationFn: () => api(`/api/team/${m.user_id}`, { method: "DELETE" }),
    onSuccess: () => {
      done();
      toast.show(`${who}'s account was deleted. Their open leads are back in the queue.`);
    },
    onError: fail,
  });
  const rotate = useMutation({
    mutationFn: () => api<Member>(`/api/team/${m.user_id}/referral-code`, { method: "POST" }),
    onSuccess: (u) => {
      done();
      toast.show(`New link code for ${who}: ${u.referral_code}`);
    },
    onError: fail,
  });
  return (
    <tr className={`border-b border-rule align-top ${m.is_active ? "" : "text-ink-3"}`}>
      <td className="px-3 py-3">
        <div className="flex items-center gap-2 font-medium">
          {who}
          {m.is_you && <span className="rounded bg-sheet-2 px-1.5 text-xs font-medium text-ink-2">You</span>}
        </div>
        {editingEmail ? (
          <form
            className="mt-1 flex max-w-xs flex-col gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              changeEmail.mutate();
            }}
          >
            <EmailField id={`email-${m.user_id}`} label={`New email for ${who}`} value={newEmail} onChange={setNewEmail} autoComplete="off" />
            <div className="flex gap-2">
              <Button type="submit" className="h-7 px-2 text-xs" busy={changeEmail.isPending} disabled={!emailOk(newEmail) || newEmail.trim().toLowerCase() === m.email}>
                Save
              </Button>
              <Button tone="ghost" className="h-7 px-2 text-xs" onClick={() => setEditingEmail(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <div className="text-xs text-ink-3">
            {m.name ? m.email : null}
            {!m.is_you && m.is_active ? (
              <button type="button" className="ml-1 inline-flex min-h-6 items-center underline hover:text-ink" onClick={() => setEditingEmail(true)} aria-label={`Change the email of ${who}`}>
                change
              </button>
            ) : null}
          </div>
        )}
        {(m.job_title || m.phone) && (
          <div className="text-xs text-ink-3">
            {[m.job_title, m.phone].filter(Boolean).join(" · ")}
          </div>
        )}
        <Link to={`/audit?target_id=${m.user_id}`} className="inline-flex min-h-6 items-center text-xs text-ink-3 underline hover:text-ink">
          History
        </Link>
        {m.role === "salesperson" && m.is_active && <LimitEditor m={m} />}
        {m.role === "salesperson" && m.referral_code && (
          <div className="text-xs text-ink-3">
            Link code <span className="tabular font-medium text-ink-2">{m.referral_code}</span>{" "}
            <button
              type="button"
              className="inline-flex min-h-6 items-center underline hover:text-ink"
              onClick={() =>
                window.confirm(`Give ${who} a new link code? Their old link and QR code stop bringing them leads.`) && rotate.mutate()
              }
            >
              new code
            </button>
          </div>
        )}
      </td>
      <td className="px-3 py-3">
        {m.is_you || !m.is_active ? (
          m.role_label
        ) : (
          <Select
            aria-label={`Role of ${who}`}
            value={m.role}
            disabled={patch.isPending}
            onChange={(e) => patch.mutate({ role: e.target.value as Role })}
            className="h-8 w-36 text-sm"
          >
            <option value="salesperson">Salesperson</option>
            <option value="admin">Admin</option>
          </Select>
        )}
      </td>
      <td className="px-3 py-3 text-sm">
        {!m.is_active ? "Deactivated" : m.invited ? inviteText(m) : m.must_change_password ? "Has not chosen a password yet" : "Active"}
        {m.invited && m.is_active ? (
          <div className="mt-1 flex gap-3 text-xs">
            <button type="button" className="inline-flex min-h-6 items-center underline hover:text-ink" disabled={resend.isPending} onClick={() => resend.mutate()}>
              Send again
            </button>
            {m.invite_expires_at ? (
              <button type="button" className="inline-flex min-h-6 items-center underline hover:text-ink" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
                Cancel invitation
              </button>
            ) : null}
          </div>
        ) : null}
        <div className="text-xs text-ink-3">{m.last_login_at ? `Last sign-in ${shortTime(m.last_login_at)}` : "Never signed in"}</div>
        {m.active_sessions ? (
          <div className="text-xs text-ink-3">
            Signed in on {m.active_sessions} device{m.active_sessions === 1 ? "" : "s"}
            {m.last_active_at ? `, active ${shortTime(m.last_active_at)}` : ""}{" "}
            {!m.is_you && (
              <button
                type="button"
                aria-expanded={showDevices}
                className="inline-flex min-h-6 items-center underline hover:text-ink"
                onClick={() => setShowDevices((v) => !v)}
              >
                {showDevices ? "hide devices" : "devices"}
              </button>
            )}
          </div>
        ) : null}
        {showDevices && (
          <div className="mt-2 w-72 max-w-full">
            {devices.isPending ? (
              <Spinner label="Loading devices" />
            ) : devices.isError ? (
              <ErrorNote error={devices.error} />
            ) : devices.data.length === 0 ? (
              <p className="text-xs text-ink-3">Not signed in anywhere now.</p>
            ) : (
              <ul aria-label={`Devices of ${who}`} className="divide-y divide-rule rounded-md border border-rule">
                {devices.data.map((d) => (
                  <SessionRow key={d.session_id} s={d} busy={endOne.isPending && endOne.variables === d.session_id} onEnd={() => endOne.mutate(d.session_id)} endLabel="Sign out" />
                ))}
              </ul>
            )}
            <Button tone="danger" className="mt-2 h-8 text-xs" busy={endAll.isPending} onClick={() => endAll.mutate()}>
              Sign out on every device
            </Button>
          </div>
        )}
        {m.locked_until ? (
          <div className="mt-1 text-xs font-medium text-danger">
            Locked until {new Date(m.locked_until).getTime() - Date.now() > 12 * 3600_000 ? dateTime(m.locked_until) : clockTime(m.locked_until)} after {m.failed_sign_ins} wrong passwords{" "}
            <button type="button" className="inline-flex min-h-6 items-center underline hover:text-ink" disabled={unlock.isPending} onClick={() => unlock.mutate()}>
              Unlock
            </button>
          </div>
        ) : m.failed_sign_ins ? (
          <div className="mt-1 text-xs text-ink-3">{m.failed_sign_ins} wrong password{m.failed_sign_ins > 1 ? "s" : ""} in a row</div>
        ) : null}
      </td>
      <td className="px-3 py-3">
        {!m.is_you && (
          <div className="flex flex-wrap justify-end gap-2">
            {m.is_active && !m.invited && canEmail && (
              <Button
                icon={<KeyRound className="size-4" aria-hidden />}
                busy={reset.isPending && reset.variables === "email"}
                onClick={() => reset.mutate("email")}
              >
                Email a reset code
              </Button>
            )}
            {m.is_active && !m.invited && (
              <Button
                tone={canEmail ? "quiet" : undefined}
                icon={canEmail ? undefined : <KeyRound className="size-4" aria-hidden />}
                busy={reset.isPending && reset.variables === "password"}
                onClick={() => window.confirm(`Make a new temporary password for ${who}? Their current password stops working.`) && reset.mutate("password")}
              >
                {canEmail ? "Temporary password" : "Reset password"}
              </Button>
            )}
            <Button
              tone={m.is_active ? "danger" : "quiet"}
              busy={patch.isPending}
              onClick={() =>
                m.is_active
                  ? window.confirm(`Deactivate ${who}? They are signed out at once and can't sign in until reactivated.`) &&
                    patch.mutate({ is_active: false })
                  : patch.mutate({ is_active: true })
              }
            >
              {m.is_active ? "Deactivate" : "Reactivate"}
            </Button>
            <Button
              tone="danger"
              busy={remove.isPending}
              onClick={() =>
                window.confirm(
                  `Delete ${who}'s account? It can't be undone. They are signed out, their name, email and phone are removed, and their open leads go back to the queue. What they did stays in the records as "Deleted user".`,
                ) && remove.mutate()
              }
            >
              Delete account
            </Button>
          </div>
        )}
      </td>
    </tr>
  );
}

export function Team() {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [creds, setCreds] = useState<Credentials | null>(null);
  const team = useQuery({ queryKey: ["team"], queryFn: () => api<Member[]>("/api/team") });
  const show = (c: Credentials) => {
    setAdding(false);
    setCreds(c);
    qc.invalidateQueries({ queryKey: ["team"] });
    qc.invalidateQueries({ queryKey: ["assignees"] }); // the new person can be given leads now
  };
  const active = team.data?.filter((m) => m.is_active).length ?? 0;
  return (
    <div className="h-full overflow-y-auto bg-sheet">
      <PageHeader title="Team">
        {!adding && (
          <Button
            tone="primary"
            icon={<Plus className="size-4" aria-hidden />}
            onClick={() => {
              setCreds(null);
              setAdding(true);
            }}
          >
            Add a person
          </Button>
        )}
      </PageHeader>
      <p className="max-w-prose px-5 pt-4 text-sm text-ink-2 md:px-8">
        Everyone who signs in to Lead desk. {team.data ? `${active} active.` : ""} Changes take effect at once: a deactivated
        person is signed out on their next click.
      </p>
      {adding && <AddPerson onAdded={show} onCancel={() => setAdding(false)} />}
      {creds && <NewPassword creds={creds} onClose={() => setCreds(null)} />}
      {team.isPending ? (
        <Spinner />
      ) : team.isError ? (
        <div className="p-6">
          <ErrorNote error={team.error} />
        </div>
      ) : team.data.length === 0 ? (
        <Empty title="No one yet" />
      ) : (
        <ScrollX label="The team" className="mt-4 px-2 md:px-5">
          <table className="w-full min-w-[40rem] text-left text-sm">
            <thead className="text-ink-3">
              <tr className="border-b border-rule">
                <th className="px-3 py-2 font-medium">Person</th>
                <th className="px-3 py-2 font-medium">Role</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {team.data.map((m) => (
                <MemberRow key={m.user_id} m={m} onCredentials={show} />
              ))}
            </tbody>
          </table>
        </ScrollX>
      )}
      <section className="mt-6 max-w-2xl px-5 pb-10 md:px-8">
        <h2 className="flex items-center gap-2 text-sm font-semibold">
          <UserRound className="size-4" aria-hidden />
          What each role can do
        </h2>
        <dl className="mt-2 grid grid-cols-[7rem_1fr] gap-y-1.5 text-sm">
          <dt className="font-medium">Admin</dt>
          <dd className="text-ink-2">{ROLE_HELP.admin}</dd>
          <dt className="font-medium">Salesperson</dt>
          <dd className="text-ink-2">{ROLE_HELP.salesperson}</dd>
        </dl>
        <p className="mt-3 text-xs text-ink-3">
          There is always at least one active admin, and nobody can change their own role or deactivate themselves.
        </p>
      </section>
    </div>
  );
}
