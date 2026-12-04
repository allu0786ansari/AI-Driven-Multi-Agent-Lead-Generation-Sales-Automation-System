import { Loader2 } from "lucide-react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

type Tone = "primary" | "quiet" | "danger" | "ghost";

const TONES: Record<Tone, string> = {
  primary: "bg-ink text-sheet hover:opacity-90 disabled:opacity-40",
  quiet: "bg-sheet text-ink border border-rule hover:bg-sheet-2 disabled:opacity-50",
  danger: "bg-sheet text-danger border border-rule hover:bg-sheet-2 disabled:opacity-50",
  ghost: "text-ink-2 hover:text-ink hover:bg-sheet-2 disabled:opacity-40",
};

export function Button({
  tone = "quiet",
  busy = false,
  icon,
  className = "",
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone; busy?: boolean; icon?: ReactNode }) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || busy}
      className={`inline-flex h-9 items-center justify-center gap-2 rounded-md px-3 text-sm font-medium transition-colors disabled:cursor-not-allowed ${TONES[tone]} ${className}`}
    >
      {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

/** A labelled control. Week 13: `error` shows under the control in red and is read out by screen
 * readers; give the control `{...describedBy(id, error, hint)}` so it is announced with it. */
export function Field({
  label,
  hint,
  children,
  htmlFor,
  error,
  required,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
  htmlFor?: string;
  error?: string | null;
  required?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={htmlFor} className="text-sm font-medium text-ink">
        {label}
        {required ? (
          <span className="ml-0.5 text-danger" aria-hidden>
            *
          </span>
        ) : null}
      </label>
      {children}
      {error ? (
        <p id={htmlFor ? `${htmlFor}-error` : undefined} role="alert" className="text-xs font-medium text-danger">
          {error}
        </p>
      ) : null}
      {hint ? (
        <div id={htmlFor ? `${htmlFor}-hint` : undefined} className="text-xs text-ink-3">
          {hint}
        </div>
      ) : null}
    </div>
  );
}

/** aria-invalid and aria-describedby for a control inside <Field htmlFor={id} error hint>. */
export function describedBy(id: string, error?: string | null, hint?: unknown) {
  const ids = [error ? `${id}-error` : "", hint ? `${id}-hint` : ""].filter(Boolean).join(" ");
  return { id, "aria-invalid": error ? (true as const) : undefined, "aria-describedby": ids || undefined };
}

const control =
  "rounded-md border border-rule bg-sheet px-3 text-[15px] text-ink placeholder:text-ink-3 focus:border-ink-2 focus:outline-none";

/** Controls are full width unless the caller sets a width (both classes would apply and w-full would win). */
function controlClass(base: string, extra?: string, defaultHeight = true): string {
  const own = extra ?? "";
  const width = /(^|\s)(?:[a-z0-9]+:)?w-/.test(own) ? "" : "w-full";
  const height = defaultHeight && !/(^|\s)h-/.test(own) ? "h-10" : "";
  return [height, width, base, control, own].filter(Boolean).join(" ");
}

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={controlClass("", props.className)} />;
}

export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={controlClass("py-2", props.className, false)} />;
}

export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={controlClass("", props.className)} />;
}

/** A box that scrolls sideways (wide tables on a phone). Week 13: keyboard users can reach and scroll
 * it (WCAG 2.1.1), and screen readers hear what it holds. */
export function ScrollX({ label, className = "", children }: { label: string; className?: string; children: ReactNode }) {
  return (
    <div role="region" aria-label={label} tabIndex={0} className={`overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-2 ${className}`}>
      {children}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-ink-3" role="status">
      <Loader2 className="size-4 animate-spin" aria-hidden />
      {label}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-2 px-6 py-10 text-ink-2">
      <p className="text-[17px] font-semibold text-ink">{title}</p>
      {children && <div className="max-w-prose text-sm leading-relaxed">{children}</div>}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  const text = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <p role="alert" className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">
      {text}
    </p>
  );
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-3 border-b border-rule px-5 pt-6 pb-4 md:px-8">
      <h1 className="wide text-2xl font-extrabold">{title}</h1>
      {children}
    </header>
  );
}
