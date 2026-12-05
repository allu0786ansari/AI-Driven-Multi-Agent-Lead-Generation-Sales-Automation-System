/** Week 14, the You page: your signed-in devices (D-078), your data and deleting your account (D-077). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Laptop, Smartphone } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { CurrentPasswordField } from "../components/password";
import { useToast } from "../components/toasts";
import { Button, ErrorNote, Field, Input, Spinner } from "../components/ui";
import { api, download } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime, shortTime } from "../lib/format";

export interface SessionInfo {
  session_id: string;
  device: string;
  ip: string | null;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  current: boolean;
}

const PHONE = /iPhone|Android|iPad/;

/** One device in a list (also used on the Team page for an admin). */
export function SessionRow({ s, onEnd, busy, endLabel }: { s: SessionInfo; onEnd: () => void; busy: boolean; endLabel: string }) {
  const Icon = PHONE.test(s.device) ? Smartphone : Laptop;
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-3" data-session={s.session_id}>
      <Icon className="size-5 shrink-0 text-ink-2" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">
          {s.device}
          {s.current && <span className="ml-2 rounded bg-ok/15 px-1.5 py-0.5 text-xs font-semibold text-ok-text">This device</span>}
        </p>
        <p className="tabular text-xs text-ink-3">
          {s.current ? "Active now" : `Last active ${shortTime(s.last_seen_at)}`} · signed in {dateTime(s.created_at)}
          {s.ip && ` · ${s.ip}`}
        </p>
      </div>
      <Button tone={s.current ? "quiet" : "danger"} busy={busy} onClick={onEnd} aria-label={`${endLabel}: ${s.device}${s.current ? " (this device)" : ""}`}>
        {endLabel}
      </Button>
    </li>
  );
}

export function Devices({ onSignOutEverywhere }: { onSignOutEverywhere: () => void }) {
  const { signOut } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: ["sessions"], queryFn: () => api<SessionInfo[]>("/api/auth/sessions"), refetchInterval: 60000 });
  const end = useMutation({
    mutationFn: (id: string) => api<{ signed_out_here: boolean }>(`/api/auth/sessions/${id}`, { method: "DELETE" }),
    onSuccess: (r) => {
      if (r.signed_out_here) {
        signOut();
        return;
      }
      void qc.invalidateQueries({ queryKey: ["sessions"] });
      toast.show("Signed out on that device.");
    },
  });
  const others = useMutation({
    mutationFn: () => api<{ ended: number }>("/api/auth/sessions/end-others", { method: "POST" }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ["sessions"] });
      toast.show(r.ended ? `Signed out on ${r.ended} other device${r.ended === 1 ? "" : "s"}.` : "No other device was signed in.");
    },
  });
  const otherCount = (list.data ?? []).filter((s) => !s.current).length;
  return (
    <section className="border-t border-rule px-5 py-8 md:px-8" aria-labelledby="devices">
      <h2 id="devices" className="text-[19px] font-semibold">
        Where you're signed in
      </h2>
      <p className="mt-1 max-w-prose text-sm text-ink-2">
        Every phone and computer signed in to your account. Sign out one you don't recognise or no longer use, then change your password.
      </p>
      <div className="mt-5 max-w-2xl">
        {list.isPending ? (
          <Spinner />
        ) : list.isError ? (
          <ErrorNote error={list.error} />
        ) : (
          <ul aria-label="Signed-in devices" className="divide-y divide-rule rounded-md border border-rule">
            {list.data.map((s) => (
              <SessionRow
                key={s.session_id}
                s={s}
                busy={end.isPending && end.variables === s.session_id}
                onEnd={() => end.mutate(s.session_id)}
                endLabel="Sign out"
              />
            ))}
          </ul>
        )}
        {end.isError && <ErrorNote error={end.error} />}
        <div className="mt-4 flex flex-wrap gap-2">
          <Button busy={others.isPending} disabled={otherCount === 0} onClick={() => others.mutate()}>
            Sign out all other devices
          </Button>
          <Button tone="ghost" onClick={onSignOutEverywhere}>
            Sign out everywhere, this one too
          </Button>
        </div>
      </div>
    </section>
  );
}

export function YourData() {
  const { me, signOut } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const [deleting, setDeleting] = useState(false);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const remove = useMutation({
    mutationFn: () => api("/api/auth/me/delete", { method: "POST", json: { password, confirm } }),
    onSuccess: () => {
      navigate("/login", { replace: true, state: { notice: "Your account was deleted. An email confirms it." } });
      signOut();
    },
  });
  return (
    <section className="border-t border-rule px-5 py-8 md:px-8" aria-labelledby="your-data">
      <h2 id="your-data" className="text-[19px] font-semibold">
        Your data
      </h2>
      <p className="mt-1 max-w-prose text-sm text-ink-2">
        A copy of everything Lead desk holds about you: your details, sign-ins, devices, what you did, the messages you sent and your
        credits (one JSON file). Customers' details belong to the business and are not in it.
      </p>
      <Button
        className="mt-4"
        busy={downloading}
        icon={<Download className="size-4" aria-hidden />}
        onClick={async () => {
          setDownloading(true);
          setDownloadError(null);
          try {
            await download("/api/auth/me/export", "lead-desk-my-data.json");
            toast.show("Downloaded.");
          } catch (e) {
            setDownloadError(e);
          } finally {
            setDownloading(false);
          }
        }}
      >
        Download my data
      </Button>
      {downloadError ? (
        <div className="mt-3 max-w-md">
          <ErrorNote error={downloadError} />
        </div>
      ) : null}

      <div className="mt-8 max-w-md rounded-md border border-danger/40 p-4">
        <h3 className="font-semibold text-danger">Delete my account</h3>
        <p className="mt-1 text-sm text-ink-2">
          You are signed out everywhere and can't sign in again. Your name, email and phone are removed; what you did (messages to customers,
          sales, the audit log) stays with the business as "Deleted user". Your open leads go back to the admins' queue.
          {me?.role === "admin" ? " The business must keep at least one admin." : ""}
        </p>
        {!deleting ? (
          <Button tone="danger" className="mt-3" onClick={() => setDeleting(true)}>
            Delete my account...
          </Button>
        ) : (
          <form
            className="mt-4 flex flex-col gap-3"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              remove.mutate();
            }}
          >
            <CurrentPasswordField id="delete-password" label="Your password" value={password} onChange={setPassword} />
            <Field label="Type DELETE to confirm" htmlFor="delete-confirm" required>
              <Input id="delete-confirm" autoComplete="off" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            </Field>
            {remove.isError && <ErrorNote error={remove.error} />}
            <div className="flex gap-2">
              <Button type="submit" tone="danger" busy={remove.isPending} disabled={!password || confirm.trim() !== "DELETE"}>
                Delete my account
              </Button>
              <Button type="button" tone="ghost" onClick={() => setDeleting(false)}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </div>
    </section>
  );
}
