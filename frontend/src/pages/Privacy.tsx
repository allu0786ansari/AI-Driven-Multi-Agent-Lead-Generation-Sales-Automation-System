/** The public privacy notice (Week 13, D-074): /privacy, for customers and staff. The link to paste
 * into Meta's lead forms. Written from the business's settings; the business edits the contact
 * details in Settings -> Privacy notice. */
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ErrorNote, Spinner } from "../components/ui";
import { api } from "../lib/api";

export interface PrivacyNotice {
  business_name: string;
  updated_on: string;
  ready: boolean;
  sections: { title: string; paragraphs: string[]; bullets: string[] }[];
}

export function Privacy() {
  const q = useQuery({ queryKey: ["privacy"], queryFn: () => api<PrivacyNotice>("/api/privacy") });
  if (q.isLoading) return <Spinner label="Loading the privacy notice" />;
  if (q.error) return <ErrorNote error={q.error} />;
  const n = q.data!;
  return (
    <main className="mx-auto max-w-2xl px-5 py-10 md:py-14">
      <p className="text-sm text-ink-3">{n.business_name}</p>
      <h1 className="wide mt-1 text-3xl font-black">Privacy notice</h1>
      <p className="mt-2 text-sm text-ink-3">Last updated {new Date(n.updated_on).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}</p>
      {n.sections.map((s) => (
        <section key={s.title} className="mt-8">
          <h2 className="text-lg font-bold">{s.title}</h2>
          {s.paragraphs.map((p) => (
            <p key={p} className="mt-2 leading-relaxed text-ink">
              {p}
            </p>
          ))}
          {s.bullets.length ? (
            <ul className="mt-2 list-disc space-y-1.5 pl-5 leading-relaxed">
              {s.bullets.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          ) : null}
        </section>
      ))}
      <p className="mt-12 text-sm">
        <Link to="/login" className="text-ink-2 underline">
          Staff sign-in
        </Link>
      </p>
    </main>
  );
}
