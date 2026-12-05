import { useMemo, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { AuthLayout, Notice } from "../components/authlayout";
import { EmailField } from "../components/email";
import { CurrentPasswordField } from "../components/password";
import { Button, ErrorNote } from "../components/ui";
import { safeReturnPath, takeEndedSession, useAuth } from "../lib/auth";

interface LoginState {
  from?: string;
  notice?: string;
  email?: string;
}

export function Login() {
  const { token, signIn } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const state = (location.state ?? {}) as LoginState;
  // Week 13: why we are here - a session that ended, a password just set, a bookmarked page.
  const [ended] = useState(() => takeEndedSession());
  // Week 14: "/" sends admins to the Overview and salespeople to their leads.
  const returnTo = useMemo(() => safeReturnPath(state.from ?? ended) ?? "/", [state.from, ended]);
  const [email, setEmail] = useState(state.email ?? params.get("email") ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  if (token) return <Navigate to={returnTo} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email, password);
      navigate(returnTo, { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Lead desk" intro="Sign in to see who is waiting for a reply.">
      <form onSubmit={submit} className="mt-8 flex flex-col gap-4" noValidate>
        {state.notice ? <Notice>{state.notice}</Notice> : null}
        {ended && !state.notice ? <Notice>Your session ended. Sign in again to carry on where you were.</Notice> : null}
        <EmailField value={email} onChange={setEmail} autoComplete="username" autoFocus={!email} />
        <CurrentPasswordField value={password} onChange={setPassword} />
        {error ? <ErrorNote error={error} /> : null}
        <Button type="submit" tone="primary" busy={busy} className="h-10" disabled={!email || !password}>
          Sign in
        </Button>
        <Link to={`/forgot-password${email ? `?email=${encodeURIComponent(email)}` : ""}`} className="text-sm text-ink-2 underline">
          Forgot your password?
        </Link>
      </form>
      <p className="mt-6 text-xs leading-relaxed text-ink-3">
        New here? Your admin sends you an invitation by email. No account yet for the shop? Create one on the server
        with <code>python -m scripts.create_user</code>.
      </p>
    </AuthLayout>
  );
}
