import { Eye, EyeOff } from "lucide-react";
import { useEffect, useId, useState, type InputHTMLAttributes, type KeyboardEvent } from "react";
import { api } from "../lib/api";
import { MIN_PASSWORD_LENGTH, STRENGTH_LABELS, strengthChecker, type Strength } from "../lib/password";
import { Field, describedBy } from "./ui";

const control =
  "h-10 w-full rounded-md border border-rule bg-sheet pl-3 pr-20 text-[15px] text-ink placeholder:text-ink-3 focus:border-ink-2 focus:outline-none";

/** A password box with Show/Hide (NIST: let people see what they type) and a Caps Lock warning. */
export function PasswordInput({
  onCapsLock,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { onCapsLock?: (on: boolean) => void }) {
  const [shown, setShown] = useState(false);
  const caps = (e: KeyboardEvent<HTMLInputElement>) => onCapsLock?.(e.getModifierState?.("CapsLock") ?? false);
  return (
    <div className="relative">
      <input {...props} type={shown ? "text" : "password"} className={control} onKeyUp={caps} onKeyDown={caps} spellCheck={false} />
      <button
        type="button"
        onClick={() => setShown((s) => !s)}
        aria-pressed={shown}
        aria-label={shown ? "Hide password" : "Show password"}
        className="absolute inset-y-1 right-1 flex items-center gap-1 rounded px-2 text-xs font-medium text-ink-2 hover:bg-rule/40 focus-visible:outline-2"
      >
        {shown ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
        {shown ? "Hide" : "Show"}
      </button>
    </div>
  );
}

/** The current password, for sign-in and re-confirming who you are. */
export function CurrentPasswordField({
  id = "current-password",
  label = "Password",
  value,
  onChange,
  autoComplete = "current-password",
  error,
}: {
  id?: string;
  label?: string;
  value: string;
  onChange: (v: string) => void;
  autoComplete?: string;
  error?: string | null;
}) {
  const [caps, setCaps] = useState(false);
  const hint = caps ? "Caps Lock is on" : undefined;
  return (
    <Field label={label} htmlFor={id} error={error} hint={hint}>
      <PasswordInput
        {...describedBy(id, error, hint)}
        autoComplete={autoComplete}
        required
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onCapsLock={setCaps}
      />
    </Field>
  );
}

interface Check {
  ok: boolean;
  problems: string[];
}

/** New password + confirm: strength meter (zxcvbn-ts), the server's own rules while typing, and the
 * two boxes must match. `onValid` tells the form when it may be sent. */
export function NewPasswordFields({
  value,
  onChange,
  confirm,
  onConfirm,
  context = {},
  onValid,
  label = "New password",
}: {
  value: string;
  onChange: (v: string) => void;
  confirm: string;
  onConfirm: (v: string) => void;
  context?: { email?: string; name?: string; business?: string };
  onValid?: (valid: boolean) => void;
  label?: string;
}) {
  const uid = useId().replace(/:/g, "");
  const id = `new-password-${uid}`;
  const confirmId = `confirm-password-${uid}`;
  const [strength, setStrength] = useState<Strength | null>(null);
  const [check, setCheck] = useState<Check | null>(null);
  const [caps, setCaps] = useState(false);
  const [touchedConfirm, setTouchedConfirm] = useState(false);
  const { email = "", name = "", business = "" } = context;

  useEffect(() => {
    if (!value) {
      setStrength(null);
      return;
    }
    let live = true;
    strengthChecker()
      .then((fn) => live && setStrength(fn(value, [email, email.split("@")[0], name, business, "lead desk"].filter(Boolean))))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [value, email, name, business]);

  useEffect(() => {
    if (value.length < MIN_PASSWORD_LENGTH) {
      setCheck(null);
      return;
    }
    const t = setTimeout(() => {
      api<Check>("/api/auth/password-check", { method: "POST", json: { password: value, email, name, business } })
        .then(setCheck)
        .catch(() => setCheck(null));
    }, 350);
    return () => clearTimeout(t);
  }, [value, email, name, business]);

  const short = value.length > 0 && value.length < MIN_PASSWORD_LENGTH;
  const mismatch = confirm.length > 0 && (touchedConfirm || confirm.length >= value.length) && confirm !== value;
  const valid = value.length >= MIN_PASSWORD_LENGTH && check?.ok === true && confirm === value;
  useEffect(() => onValid?.(valid), [valid, onValid]);

  const error = check && !check.ok ? check.problems[0] : null;
  const score = strength?.score ?? 0;
  const colors = ["bg-danger", "bg-danger", "bg-warm", "bg-cold", "bg-cold"];
  const hint = (
    <div className="flex flex-col gap-1.5">
      {caps ? <span className="font-medium text-ink">Caps Lock is on</span> : null}
      <span>
        At least {MIN_PASSWORD_LENGTH} characters. A few unrelated words are easy to remember and hard to guess, like
        “mango lassi on sunday”. Spaces and any language are fine.
      </span>
      {value ? (
        <span className="flex items-center gap-2" aria-live="polite">
          <span className="flex h-1.5 w-28 gap-0.5" aria-hidden>
            {[0, 1, 2, 3].map((i) => (
              <span key={i} className={`h-full flex-1 rounded-sm ${i < Math.max(1, score) ? colors[score] : "bg-rule"}`} />
            ))}
          </span>
          <span>
            {short ? `${value.length} of ${MIN_PASSWORD_LENGTH} characters` : STRENGTH_LABELS[score]}
            {!short && strength?.warning ? ` - ${strength.warning}` : ""}
          </span>
        </span>
      ) : null}
    </div>
  );
  return (
    <>
      <Field label={label} htmlFor={id} error={error} hint={hint} required>
        <PasswordInput
          {...describedBy(id, error, hint)}
          autoComplete="new-password"
          required
          minLength={MIN_PASSWORD_LENGTH}
          maxLength={128}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onCapsLock={setCaps}
        />
      </Field>
      <Field label="Type it again" htmlFor={confirmId} error={mismatch ? "The two passwords are not the same" : null} required>
        <PasswordInput
          {...describedBy(confirmId, mismatch ? "x" : null)}
          autoComplete="new-password"
          required
          value={confirm}
          onChange={(e) => onConfirm(e.target.value)}
          onBlur={() => setTouchedConfirm(true)}
          onCapsLock={setCaps}
        />
      </Field>
    </>
  );
}
