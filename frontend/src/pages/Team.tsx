import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Check, Copy, KeyRound, Plus, UserRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useToast } from "../components/toasts";
import { Button, Empty, ErrorNote, Field, Input, PageHeader, Select, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { clockTime, dateTime, shortTime } from "../lib/format";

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
}

interface Credentials {
  member: Member;
  temporary_password: string;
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
      <button type="button" className="text-left text-xs text-ink-3 hover:text-ink" onClick={() => setEditing(true)}>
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
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(creds.temporary_password);
      setCopied(true);
    } catch {
      /* clipboard blocked: the password is on screen to copy by hand */
    }
  };
  const who = creds.member.name || creds.member.email;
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
  const add = useMutation({
    mutationFn: () => api<Credentials>("/api/team", { method: "POST", json: { email, name, role } }),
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
        <Field label="Email" htmlFor="m-email" hint="They sign in with this.">
          <Input id="m-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="ravi@yourshop.in" />
        </Field>
      </div>
      <Field label="Role" htmlFor="m-role" hint={ROLE_HELP[role]}>
        <Select id="m-role" value={role} onChange={(e) => setRole(e.target.value as Role)} className="w-48">
          <option value="salesperson">Salesperson</option>
          <option value="admin">Admin</option>
        </Select>
      </Field>
      {add.isError && <ErrorNote error={add.error} />}
      <div className="flex gap-2">
        <Button type="submit" tone="primary" busy={add.isPending}>
          Add and make a password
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
    mutationFn: () => api<Credentials>(`/api/team/${m.user_id}/reset-password`, { method: "POST" }),
    onSuccess: (c) => {
      done();
      onCredentials(c);
    },
    onError: fail,
  });
  const who = m.name || m.email;
  const unlock = useMutation({
    mutationFn: () => api<Member>(`/api/team/${m.user_id}/unlock`, { method: "POST" }),
    onSuccess: () => {
      done();
      toast.show(`${who} can sign in again.`);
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
        {m.name && <div className="text-xs text-ink-3">{m.email}</div>}
        <Link to={`/audit?target_id=${m.user_id}`} className="text-xs text-ink-3 underline hover:text-ink">
          History
        </Link>
        {m.role === "salesperson" && m.is_active && <LimitEditor m={m} />}
        {m.role === "salesperson" && m.referral_code && (
          <div className="text-xs text-ink-3">
            Link code <span className="tabular font-medium text-ink-2">{m.referral_code}</span>{" "}
            <button
              type="button"
              className="underline hover:text-ink"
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
        {!m.is_active ? "Deactivated" : m.must_change_password ? "Has not chosen a password yet" : "Active"}
        <div className="text-xs text-ink-3">{m.last_login_at ? `Last sign-in ${shortTime(m.last_login_at)}` : "Never signed in"}</div>
        {m.locked_until ? (
          <div className="mt-1 text-xs font-medium text-danger">
            Locked until {new Date(m.locked_until).getTime() - Date.now() > 12 * 3600_000 ? dateTime(m.locked_until) : clockTime(m.locked_until)} after {m.failed_sign_ins} wrong passwords{" "}
            <button type="button" className="underline hover:text-ink" disabled={unlock.isPending} onClick={() => unlock.mutate()}>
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
            {m.is_active && (
              <Button
                icon={<KeyRound className="size-4" aria-hidden />}
                busy={reset.isPending}
                onClick={() => window.confirm(`Make a new temporary password for ${who}? Their current password stops working.`) && reset.mutate()}
              >
                Reset password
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
        <div className="mt-4 overflow-x-auto px-2 md:px-5">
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
        </div>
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
