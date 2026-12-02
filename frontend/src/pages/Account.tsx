import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { LogOut } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { NAV } from "../components/shell";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, Field, Input, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime } from "../lib/format";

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
  const more = NAV.slice(4).filter((n) => !n.permission || can(n.permission));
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
  const { me } = useAuth();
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
    </div>
  );
}
