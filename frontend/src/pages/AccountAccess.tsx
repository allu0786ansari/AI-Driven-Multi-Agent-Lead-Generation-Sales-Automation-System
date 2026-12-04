/** Signed-out account pages (Week 13, D-072): forgot password, reset with the emailed code, and
 * accepting an invitation. After each, the person signs in normally (OWASP: no automatic sign-in). */
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AuthLayout, Notice } from "../components/authlayout";
import { EmailField, emailOk } from "../components/email";
import { NewPasswordFields } from "../components/password";
import { Button, ErrorNote, Field, Input, Spinner, describedBy } from "../components/ui";
import { ApiError, api } from "../lib/api";

export function ForgotPassword() {
  const [params] = useSearchParams();
  const [email, setEmail] = useState(params.get("email") ?? "");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ message: string }>("/api/auth/forgot", { method: "POST", json: { email } });
      setSent(r.message);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Forgot your password?" intro="Enter your email. We'll send you a 6-digit code to choose a new password.">
      <form onSubmit={submit} className="mt-8 flex flex-col gap-4" noValidate>
        <EmailField value={email} onChange={setEmail} autoComplete="username" autoFocus={!email} />
        {sent ? <Notice>{sent}</Notice> : null}
        {error ? <ErrorNote error={error} /> : null}
        {sent ? (
          <Link
            to={`/reset-password?email=${encodeURIComponent(email)}`}
            className="flex h-10 items-center justify-center rounded-md bg-ink px-4 text-sm font-semibold text-sheet"
          >
            I have the code
          </Link>
        ) : (
          <Button type="submit" tone="primary" busy={busy} className="h-10" disabled={!emailOk(email)}>
            Send me a code
          </Button>
        )}
        {sent ? (
          <Button type="submit" tone="quiet" busy={busy}>
            Send another code
          </Button>
        ) : null}
        <Link to="/login" className="text-sm text-ink-2 underline">
          Back to sign in
        </Link>
      </form>
    </AuthLayout>
  );
}

export function ResetPassword() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [email, setEmail] = useState(params.get("email") ?? "");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [valid, setValid] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const digits = code.replace(/\D/g, "");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ message: string }>("/api/auth/reset", {
        method: "POST",
        json: { email, code: digits, new_password: password },
      });
      navigate("/login", { replace: true, state: { notice: r.message, email } });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const codeError = code && digits.length !== 6 && code.length >= 6 ? "The code has 6 digits" : null;
  return (
    <AuthLayout title="Choose a new password" intro="Enter the 6-digit code from the email and your new password.">
      <form onSubmit={submit} className="mt-8 flex flex-col gap-4" noValidate>
        <EmailField value={email} onChange={setEmail} autoComplete="username" />
        <Field label="Code from the email" htmlFor="code" error={codeError} hint="It works for 15 minutes." required>
          <Input
            {...describedBy("code", codeError, true)}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9 ]*"
            maxLength={9}
            required
            autoFocus={!!email}
            className="w-40 font-mono text-lg tracking-[0.3em]"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </Field>
        <NewPasswordFields value={password} onChange={setPassword} confirm={confirm} onConfirm={setConfirm} context={{ email }} onValid={setValid} />
        {error ? <ErrorNote error={error} /> : null}
        <Button type="submit" tone="primary" busy={busy} className="h-10" disabled={!valid || digits.length !== 6 || !emailOk(email)}>
          Change my password
        </Button>
        <p className="text-sm text-ink-2">
          No email? Check your spam folder, or{" "}
          <Link to={`/forgot-password?email=${encodeURIComponent(email)}`} className="underline">
            send a new code
          </Link>
          .
        </p>
      </form>
    </AuthLayout>
  );
}

interface Invitation {
  email: string;
  name: string;
  business_name: string;
  expires_at: string;
}

export function AcceptInvite() {
  const navigate = useNavigate();
  // The token is in the fragment (#...): never sent to the server with the page, never in logs.
  const [token] = useState(() => decodeURIComponent(window.location.hash.replace(/^#/, "")));
  const [invite, setInvite] = useState<Invitation | null>(null);
  const [gone, setGone] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [valid, setValid] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (token.length < 20) {
      setGone("This link is not complete. Open it again from the email, or ask your admin for a new invitation.");
      return;
    }
    api<Invitation>("/api/auth/invite/check", { method: "POST", json: { token } }).then(setInvite, (err) =>
      setGone(err instanceof ApiError ? err.message : "This invitation can't be opened right now."),
    );
  }, [token]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ email: string; message: string }>("/api/auth/invite/accept", {
        method: "POST",
        json: { token, password },
      });
      history.replaceState(null, "", window.location.pathname); // the link is used: forget it
      navigate("/login", { replace: true, state: { notice: r.message, email: r.email } });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  if (gone) {
    return (
      <AuthLayout title="This invitation doesn't work">
        <div className="mt-8 flex flex-col gap-4">
          <ErrorNote error={new Error(gone)} />
          <Link to="/login" className="text-sm text-ink-2 underline">
            Go to sign in
          </Link>
        </div>
      </AuthLayout>
    );
  }
  if (!invite) return <Spinner label="Opening your invitation" />;
  return (
    <AuthLayout
      title={`Welcome${invite.name ? `, ${invite.name.split(" ")[0]}` : ""}`}
      intro={
        <>
          You're joining <b>{invite.business_name}</b> on Lead desk as <b>{invite.email}</b>. Choose your password.
        </>
      }
    >
      <form onSubmit={submit} className="mt-8 flex flex-col gap-4" noValidate>
        <input type="email" autoComplete="username" value={invite.email} readOnly hidden />
        <NewPasswordFields
          label="Your password"
          value={password}
          onChange={setPassword}
          confirm={confirm}
          onConfirm={setConfirm}
          context={{ email: invite.email, name: invite.name, business: invite.business_name }}
          onValid={setValid}
        />
        {error ? <ErrorNote error={error} /> : null}
        <Button type="submit" tone="primary" busy={busy} className="h-10" disabled={!valid}>
          Set my password
        </Button>
      </form>
    </AuthLayout>
  );
}
