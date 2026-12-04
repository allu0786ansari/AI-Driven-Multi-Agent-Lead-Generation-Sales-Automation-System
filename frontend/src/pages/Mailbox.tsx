/** The test mailbox (Week 13, D-070): emails the server kept instead of sending, because email isn't set
 * up. Only on test installations (never in production): the server answers 404 otherwise. */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Empty, ErrorNote, Field, Input, Spinner } from "../components/ui";
import { ApiError, api } from "../lib/api";
import { dateTime } from "../lib/format";

interface Mail {
  email_id: string;
  to: string;
  subject: string;
  purpose: string;
  created_at: string;
  text: string;
}

export function Mailbox() {
  const [to, setTo] = useState("");
  const q = useQuery({
    queryKey: ["mailbox", to],
    queryFn: () => api<Mail[]>(`/api/mailbox${to.trim() ? `?to=${encodeURIComponent(to.trim().toLowerCase())}` : ""}`),
    refetchInterval: 3000,
    retry: false,
  });
  const off = q.error instanceof ApiError && q.error.status === 404;
  return (
    <main className="mx-auto max-w-3xl px-5 py-10">
      <h1 className="wide text-3xl font-black">Test mailbox</h1>
      <p className="mt-2 text-ink-2">
        Email is not set up on this test server, so invitations, codes and notices appear here instead of being sent.
        They are kept for a day. On a real server they are sent by email and this page is switched off.
      </p>
      <div className="mt-6 max-w-sm">
        <Field label="Only emails to" htmlFor="mailbox-to">
          <Input id="mailbox-to" type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="name@shop.in" />
        </Field>
      </div>
      <div className="mt-6 flex flex-col gap-4">
        {q.isLoading ? <Spinner label="Loading" /> : null}
        {off ? <ErrorNote error={new Error("The test mailbox is off on this server: emails are really sent.")} /> : null}
        {q.error && !off ? <ErrorNote error={q.error} /> : null}
        {q.data && q.data.length === 0 ? <Empty title="No emails yet">They appear here within a few seconds.</Empty> : null}
        {q.data?.map((m) => (
          <article key={m.email_id} className="rounded-lg border border-rule bg-sheet p-4" aria-label={m.subject}>
            <p className="text-xs text-ink-3">
              To <b className="text-ink-2">{m.to}</b> · {dateTime(m.created_at)}
            </p>
            <h2 className="mt-1 font-bold">{m.subject}</h2>
            <pre className="mt-3 font-sans text-sm leading-relaxed whitespace-pre-wrap text-ink [overflow-wrap:anywhere]">{m.text}</pre>
          </article>
        ))}
      </div>
    </main>
  );
}
