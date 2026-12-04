import { useState } from "react";
import { emailProblem, suggestEmail } from "../lib/email";
import { Field, Input, describedBy } from "./ui";

/** An email box with the server's rules (shown after leaving the box) and a "Did you mean ...?" hint. */
export function EmailField({
  id = "email",
  label = "Email",
  value,
  onChange,
  autoComplete = "email",
  required = true,
  serverError,
  autoFocus,
}: {
  id?: string;
  label?: string;
  value: string;
  onChange: (v: string) => void;
  autoComplete?: string;
  required?: boolean;
  serverError?: string | null;
  autoFocus?: boolean;
}) {
  const [left, setLeft] = useState(false);
  const problem = left && value ? emailProblem(value) : null;
  const error = problem ?? serverError ?? null;
  const suggestion = !problem && value ? suggestEmail(value) : null;
  const hint = suggestion ? (
    <span>
      Did you mean{" "}
      <button type="button" className="font-medium text-ink underline" onClick={() => onChange(suggestion)}>
        {suggestion}
      </button>
      ?
    </span>
  ) : undefined;
  return (
    <Field label={label} htmlFor={id} error={error} hint={hint} required={required}>
      <Input
        {...describedBy(id, error, hint)}
        type="email"
        inputMode="email"
        autoComplete={autoComplete}
        autoCapitalize="none"
        spellCheck={false}
        required={required}
        maxLength={254}
        autoFocus={autoFocus}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onBlur={() => setLeft(true)}
      />
    </Field>
  );
}

/** True when the form may be sent (no visible problem). */
export function emailOk(value: string): boolean {
  return emailProblem(value) === null;
}
