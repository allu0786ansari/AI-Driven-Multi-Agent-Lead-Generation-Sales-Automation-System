/** Week 14: overview, devices, profile and theme, your data, deleting accounts, errors, performance,
 * export, error reporting from the browser, the staging banner. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Shell } from "../components/shell";
import { StagingBanner } from "../components/errors";
import { pagePath, reportError } from "../lib/monitoring";
import { Account } from "./Account";
import { Overview, type OverviewData } from "./Overview";
import { Settings } from "./Settings";
import { Team } from "./Team";
import { member, person, serve, signedIn, wrap, wrapAt } from "./testkit";

signedIn();
afterEach(() => {
  delete document.documentElement.dataset.theme;
  vi.restoreAllMocks();
});

const OVERVIEW: OverviewData = {
  generated_at: "2026-12-08T05:00:00Z",
  attention: [
    { level: "bad", text: "3 leads waiting for an owner, the oldest for 5 h.", link: "/leads?view=unassigned" },
    { level: "warn", text: "Ravi is at their open-lead limit.", link: "/team" },
  ],
  leads: { unassigned: 3, oldest_unassigned_minutes: 300, needs_you: 2, hot_unanswered: 1, open: 14 },
  today: { new_leads: 6, bought: 1, messages_in: 20, messages_out: 18 },
  team: [
    { user_id: "u1", name: "Meena", role: "admin", open_leads: 0, limit: null, active_now: true, last_active_at: "2026-12-08T05:00:00Z" },
    { user_id: "u2", name: "Ravi", role: "salesperson", open_leads: 15, limit: 15, active_now: false, last_active_at: null },
  ],
  alerts_unread: 4,
  system: {
    status: "degraded",
    checks: [{ key: "offsite", label: "Off-site backup", status: "bad", detail: "Failed: bucket missing" }],
    open_errors: 2,
    new_errors_24h: 1,
    requests_last_hour: 120,
    p95_ms_last_hour: 250,
    error_rate_last_hour: 0.01,
    slow: false,
  },
};

const SESSIONS = [
  { session_id: "s-here", device: "Chrome on Windows", ip: "10.0.0.5", created_at: "2026-12-08T04:00:00Z", last_seen_at: "2026-12-08T05:00:00Z", expires_at: "2026-12-08T16:00:00Z", current: true },
  { session_id: "s-phone", device: "Safari on iPhone", ip: "10.0.0.9", created_at: "2026-12-07T04:00:00Z", last_seen_at: "2026-12-07T09:00:00Z", expires_at: "2026-12-07T16:00:00Z", current: false },
]; // prettier-ignore

const ACCOUNT = {
  "GET /api/auth/sessions": SESSIONS,
  "GET /api/me/alerts": { email_on: true, telegram_chat_id: "", kinds: [], email: "ravi@shop.in", mode: "log", channels: [] },
  "GET /api/me/push": { public_key: "", devices: [] },
};

describe("Overview (admins)", () => {
  it("says what needs attention, with links, and the team and system at a glance", async () => {
    serve({ "GET /api/auth/me": person("admin"), "GET /api/overview": OVERVIEW });
    wrap(<Overview />);
    const link = await screen.findByRole("link", { name: /3 leads waiting for an owner/ });
    expect(link).toHaveAttribute("href", "/leads?view=unassigned");
    expect(screen.getByText("New leads today").nextSibling).toHaveTextContent("6");
    expect(screen.getByText("oldest 5 h")).toBeInTheDocument();
    expect(screen.getByText("1 of 2 signed in and active in the last 15 minutes.")).toBeInTheDocument();
    expect(screen.getByText("15 / 15")).toBeInTheDocument();
    expect(screen.getByText("Working, with problems")).toBeInTheDocument();
    expect(screen.getByText("Failed: bucket missing")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "2 (1 new today)" })).toHaveAttribute("href", "/settings/errors");
  });

  it("is the first page in an admin's menu, and not in a salesperson's", async () => {
    const common = { "GET /api/leads/counts": { needs_you: 0 }, "GET /api/notifications/unread-count": { unread: 0 } };
    serve({ ...common, "GET /api/auth/me": person("admin") });
    const admin = wrap(<Shell live="live" />);
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    await within(nav).findByText("Team");
    expect(within(nav).getAllByRole("link")[0]).toHaveTextContent("Overview");
    admin.unmount();
    serve({ ...common, "GET /api/auth/me": person("salesperson") });
    wrap(<Shell live="live" />);
    const salesNav = screen.getAllByRole("navigation", { name: "Main" })[0];
    await within(salesNav).findByText("My performance");
    expect(within(salesNav).queryByText("Overview")).toBeNull();
  });
});

describe("You page: devices, profile, your data", () => {
  it("lists your devices and signs one out, or all the others", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("salesperson"),
      ...ACCOUNT,
      "DELETE /api/auth/sessions/s-phone": { signed_out_here: false, ended: 1 },
      "POST /api/auth/sessions/end-others": { signed_out_here: false, ended: 1 },
    });
    wrap(<Account />);
    const list = await screen.findByRole("list", { name: "Signed-in devices" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Chrome on Windows");
    expect(rows[0]).toHaveTextContent("This device");
    expect(rows[1]).toHaveTextContent("Safari on iPhone");
    await user.click(within(rows[1]).getByRole("button", { name: "Sign out: Safari on iPhone" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/auth/sessions/s-phone")).toBe(true));
    await user.click(screen.getByRole("button", { name: "Sign out all other devices" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/auth/sessions/end-others")).toBe(true));
  });

  it("saves phone and job title, and the theme at once", async () => {
    const user = userEvent.setup();
    const calls = serve({ "GET /api/auth/me": person("salesperson"), ...ACCOUNT, "PATCH /api/auth/me": person("salesperson") });
    wrap(<Account />);
    await user.type(await screen.findByLabelText(/^Phone/), "98765 43210");
    await user.type(screen.getByLabelText(/^Job title/), "Sales executive");
    await user.click(screen.getByRole("button", { name: "Save details" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ name: "Ravi", phone: "98765 43210", job_title: "Sales executive" }),
    );
    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH" && (c.body as { theme?: string }).theme === "dark")).toBe(true));
  });

  it("deletes your account only with your password and the word DELETE", async () => {
    const user = userEvent.setup();
    const calls = serve({ "GET /api/auth/me": person("salesperson"), ...ACCOUNT, "POST /api/auth/me/delete": {} });
    wrap(<Account />);
    await user.click(await screen.findByRole("button", { name: "Delete my account..." }));
    const submit = screen.getByRole("button", { name: "Delete my account" });
    await user.type(screen.getByLabelText(/^Your password/), "my secret passphrase");
    await user.type(screen.getByLabelText(/^Type DELETE/), "delete");
    expect(submit).toBeDisabled();
    await user.clear(screen.getByLabelText(/^Type DELETE/));
    await user.type(screen.getByLabelText(/^Type DELETE/), "DELETE");
    await user.click(submit);
    await waitFor(() =>
      expect(calls.find((c) => c.url === "/api/auth/me/delete")?.body).toEqual({ password: "my secret passphrase", confirm: "DELETE" }),
    );
  });
});

describe("Team page, Week 14", () => {
  it("shows a person's details and devices, signs them out, and deletes an account", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const ravi = member({ user_id: "u2", email: "ravi@shop.in", name: "Ravi", job_title: "Sales executive", phone: "+919876543210", active_sessions: 2, last_active_at: "2026-12-08T05:00:00Z", last_login_at: "2026-12-08T04:00:00Z" });
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/team/email": { can_email: true, live: false, test_mailbox: true },
      "GET /api/team/u2/sessions": SESSIONS.map((s) => ({ ...s, current: false })),
      "DELETE /api/team/u2/sessions/s-phone": {},
      "DELETE /api/team/u2/sessions": { ended: 2 },
      "DELETE /api/team/u2": {},
      "GET /api/team": [member({ user_id: "u1", email: "owner@shop.in", name: "Meena", role: "admin", role_label: "Admin", is_you: true }), ravi],
    }); // prettier-ignore
    wrap(<Team />);
    expect(await screen.findByText("Sales executive · +919876543210")).toBeInTheDocument();
    expect(screen.getByText(/Signed in on 2 devices/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "devices" }));
    const list = await screen.findByRole("list", { name: "Devices of Ravi" });
    await user.click(within(list).getByRole("button", { name: "Sign out: Safari on iPhone" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/team/u2/sessions/s-phone")).toBe(true));
    await user.click(screen.getByRole("button", { name: "Sign out on every device" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/team/u2/sessions")).toBe(true));
    await user.click(screen.getByRole("button", { name: "Delete account" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/team/u2")).toBe(true));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("can't be undone"));
  });
});

describe("Settings: errors, performance, export", () => {
  const group = {
    group_id: "g1", source: "browser", kind: "TypeError", message: "x is undefined", location: "at Lt (/assets/index.js",
    status: "open", count: 7, users_affected: 2, first_seen_at: "2026-12-07T05:00:00Z", last_seen_at: "2026-12-08T05:00:00Z",
    first_release: "0.14.0-week14", last_release: "0.14.0-week14", resolved_at: null, resolved_by: null, regressed_at: "2026-12-08T05:00:00Z",
  }; // prettier-ignore

  it("lists errors grouped, opens one and marks it resolved", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/system/errors/g1": { ...group, events: [{ at: "2026-12-08T05:00:00Z", trace_id: "abc123", user_id: "u2", user_name: "Ravi", release: "0.14.0", where: "/leads/:id", device: "Chrome on Windows", detail: "TypeError: x is undefined\n at Lt" }] },
      "PATCH /api/system/errors/g1": { ...group, status: "resolved" },
      "GET /api/system/errors": { groups: [group], counts: { open: 1, resolved: 4, ignored: 0 }, last_24h: 7 },
    }); // prettier-ignore
    wrapAt("/settings/errors", "/settings/:section", <Settings />);
    expect(await screen.findByText("x is undefined")).toBeInTheDocument();
    expect(screen.getByText("Came back")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Resolved (4)" })).toBeInTheDocument();
    expect(screen.getByText(/7 times · 2 people/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /TypeError/ }));
    expect(await screen.findByText(/Ravi · Chrome on Windows · trace abc123/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark resolved" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ status: "resolved" }));
  });

  it("shows response times, the slowest routes and page loads with Google's ratings", async () => {
    const s = { count: 0, errors: 0, error_rate: 0, mean: null, p50: null, p75: null, p95: null, p99: null, max: 0 };
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/system/performance": {
        hours: 24, slow_ms: 2000,
        http: { ...s, count: 1200, errors: 3, error_rate: 0.0025, p50: 25, p95: 250, p99: 1000, max: 1800 },
        series: [{ at: "2026-12-08T04:00:00Z", count: 100, errors: 0, p95: 250 }],
        routes: [{ ...s, name: "GET /api/leads/{lead_id}", count: 300, p50: 50, p95: 500, max: 900 }],
        jobs: [], model: [{ ...s, name: "ollama:qwen2.5:7b", count: 40, p50: 5000, p95: 10000, max: 12000 }],
        vitals: [
          { name: "LCP", count: 30, p75: 2300, rating: "good", good: 2500, poor: 4000, worst_pages: [] },
          { name: "CLS", count: 30, p75: 0.31, rating: "poor", good: 0.1, poor: 0.25, worst_pages: [{ page: "/leads/:id", p75: 0.31, count: 10 }] },
        ],
        queue: { pending: 0, oldest_waiting_seconds: 0 },
      },
    }); // prettier-ignore
    wrapAt("/settings/performance", "/settings/:section", <Settings />);
    expect(await screen.findByText("1200")).toBeInTheDocument();
    expect(screen.getByText("alert above 2.0 s")).toBeInTheDocument();
    expect(screen.getByText("GET /api/leads/{lead_id}")).toBeInTheDocument();
    expect(screen.getByText("ollama:qwen2.5:7b")).toBeInTheDocument();
    expect(screen.getByText("Good")).toBeInTheDocument();
    expect(screen.getByText("Poor")).toBeInTheDocument();
    expect(screen.getByText("Slowest: /leads/:id")).toBeInTheDocument();
    expect(screen.getByText("0.31")).toBeInTheDocument();
  });

  it("exports all the business's data", async () => {
    const user = userEvent.setup();
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const calls = serve({ "GET /api/auth/me": person("admin"), "GET /api/export/business": {} });
    wrapAt("/settings/export", "/settings/:section", <Settings />);
    await user.click(await screen.findByRole("button", { name: "Download all data (ZIP)" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/export/business")).toBe(true));
  });
});

describe("the dashboard reports its own errors", () => {
  it("sends each error once, with the page but no IDs", async () => {
    window.history.pushState({}, "", "/leads/3f2a9c1e-4b5d-4f70-8a9b-0c1d2e3f4a5b");
    const calls = serve({ "POST /api/client-errors": { accepted: true } });
    const err = new TypeError("cannot read 'x' of undefined (once)");
    reportError(err);
    reportError(err);
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/client-errors")).toHaveLength(1));
    const body = calls[0].body as { kind: string; page: string; message: string };
    expect(body.kind).toBe("TypeError");
    expect(body.page).toBe("/leads/:id");
    expect(pagePath("/performance/u-12345678901234567")).toBe("/performance/u-12345678901234567");
    expect(pagePath("/leads/0123456789abcdef0123")).toBe("/leads/:id");
    window.history.pushState({}, "", "/");
  });

  it("a staging copy says so on every screen", async () => {
    serve({ "GET /api/health": { status: "ok", env: "staging" } });
    render(<StagingBanner />);
    expect(await screen.findByRole("note")).toHaveTextContent("Staging");
  });

  it("nothing is shown on the real one", async () => {
    const calls = serve({ "GET /api/health": { status: "ok", env: "production" } });
    render(<StagingBanner />);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(screen.queryByRole("note")).toBeNull();
  });
});
