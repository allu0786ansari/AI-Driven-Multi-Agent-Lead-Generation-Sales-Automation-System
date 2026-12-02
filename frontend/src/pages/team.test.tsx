import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Shell } from "../components/shell";
import { ToastProvider } from "../components/toasts";
import { setToken } from "../lib/api";
import { AuthProvider, type Me, type Permission } from "../lib/auth";
import { Performance, TeamPerformance } from "./Performance";
import { Settings } from "./Settings";
import { Team, type Member } from "./Team";

const ALL: Permission[] = [
  "leads.view", "leads.view_all", "leads.work", "leads.assign", "leads.erase", "catalog.view", "catalog.manage",
  "templates.view", "nurture.view", "nurture.run", "settings.view", "settings.manage", "analytics.view", "costs.view",
  "performance.own", "performance.team", "system.view", "team.manage", "audit.view", "notifications",
]; // prettier-ignore
const SALES: Permission[] = ["leads.view", "leads.work", "catalog.view", "templates.view", "notifications", "performance.own"];

function person(role: "admin" | "salesperson"): Me {
  return {
    user_id: role === "admin" ? "u-admin" : "u-ravi",
    business_id: "b1",
    email: role === "admin" ? "owner@shop.in" : "ravi@shop.in",
    name: role === "admin" ? "Meena" : "Ravi",
    role,
    role_label: role === "admin" ? "Admin" : "Salesperson",
    permissions: role === "admin" ? ALL : SALES,
    must_change_password: false,
    business_name: "Sharma Kitchen",
    product_category: "Kitchen",
    last_login_at: null,
  };
}

const member = (over: Partial<Member>): Member => ({
  user_id: "u",
  email: "x@shop.in",
  name: "",
  role: "salesperson",
  role_label: "Salesperson",
  is_active: true,
  must_change_password: false,
  created_at: "2026-12-01T10:00:00Z",
  last_login_at: null,
  is_you: false,
  referral_code: null,
  max_open_leads: null,
  open_leads: 0,
  ...over,
});

type Handler = (url: string, init?: RequestInit) => unknown;

function serve(routes: Record<string, Handler | unknown>) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null });
      const key = Object.keys(routes).find((k) => `${method} ${url}`.startsWith(k));
      if (!key) return new Response(JSON.stringify({ detail: `no mock for ${method} ${url}` }), { status: 404 });
      const r = routes[key];
      const body = typeof r === "function" ? (r as Handler)(url, init) : r;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  return calls;
}

function wrap(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ToastProvider>
          <AuthProvider>{children}</AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => setToken("t"));
afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
});

describe("Team page", () => {
  it("lists the team and never offers actions on yourself", async () => {
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/team": [
        member({ user_id: "u-admin", email: "owner@shop.in", name: "Meena", role: "admin", role_label: "Admin", is_you: true }),
        member({ user_id: "u-ravi", email: "ravi@shop.in", name: "Ravi", must_change_password: true }),
        member({ user_id: "u-old", email: "old@shop.in", is_active: false }),
      ],
    });
    wrap(<Team />);
    const rows = await screen.findAllByRole("row");
    const [, me, ravi, old] = rows;
    expect(within(me).getByText("You")).toBeInTheDocument();
    expect(within(me).queryByRole("button")).toBeNull();
    expect(within(ravi).getByText("Has not chosen a password yet")).toBeInTheDocument();
    expect(within(ravi).getByRole("button", { name: /Reset password/ })).toBeInTheDocument();
    expect(within(ravi).getByLabelText("Role of Ravi")).toHaveValue("salesperson");
    expect(within(old).getByRole("button", { name: "Reactivate" })).toBeInTheDocument();
    expect(within(old).queryByRole("button", { name: /Reset password/ })).toBeNull();
  });

  it("shows the temporary password once after adding a person", async () => {
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/team": [],
      "POST /api/team": {
        member: member({ user_id: "u-new", email: "priya@shop.in", name: "Priya", must_change_password: true }),
        temporary_password: "k7mq-x2fa-9hte",
      },
    });
    wrap(<Team />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a person" }));
    await userEvent.type(screen.getByLabelText("Name"), "Priya");
    await userEvent.type(screen.getByLabelText(/Email/), "priya@shop.in");
    await userEvent.click(screen.getByRole("button", { name: "Add and make a password" }));
    expect(await screen.findByTestId("temporary-password")).toHaveTextContent("k7mq-x2fa-9hte");
    expect(screen.getByText("Give these to Priya")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ email: "priya@shop.in", name: "Priya", role: "salesperson" });
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByTestId("temporary-password")).toBeNull();
  });
});

describe("navigation by role", () => {
  const common = { "GET /api/leads/counts": { needs_you: 0 }, "GET /api/notifications/unread-count": { unread: 0 } };

  it("a salesperson has their own pages", async () => {
    serve({ ...common, "GET /api/auth/me": person("salesperson") });
    wrap(<Shell live="live" />);
    expect(await screen.findByText("Ravi")).toBeInTheDocument();
    expect(screen.getByText(/Salesperson/)).toBeInTheDocument();
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    const labels = within(nav).getAllByRole("link").map((a) => a.textContent?.replace(/\d+$/, "").trim());
    expect(labels).toEqual(["Leads", "Alerts", "My performance", "Products", "Ravi · Salesperson"]);
  });

  it("an admin runs the business", async () => {
    serve({ ...common, "GET /api/auth/me": person("admin") });
    wrap(<Shell live="live" />);
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    expect(await within(nav).findByText("Team")).toBeInTheDocument();
    for (const label of ["Analytics", "Performance", "Settings", "Activity"]) expect(within(nav).getByText(label)).toBeInTheDocument();
    expect(within(nav).queryByText("My performance")).toBeNull();
  });
});

describe("Settings without settings.manage", () => {
  it("are shown but cannot be changed", async () => {
    serve({
      "GET /api/auth/me": { ...person("salesperson"), permissions: [...SALES, "settings.view"] },
      "GET /api/settings/qualification": {
        questions: ["product"],
        weights: { product: 20 },
        hot_threshold: 70,
        warm_threshold: 40,
      },
      "GET /api/settings/nurture": { enabled: true, steps: [{ template: "nurture_followup_1", after_hours: 72, params: [] }], offer_text: "", max_follow_ups: 3, send_window: { start_hour: 9, end_hour: 20 } },
      "GET /api/templates": { templates: [] },
      "GET /api/nurture/upcoming": { upcoming: [], not_planned: {}, sent_last_7_days: 0 },
      "GET /api/settings/content-products": { links: {} },
      "GET /api/settings/assignment": { max_open_leads: 15, work_from_hour: 10, work_until_hour: 19 },
      "GET /api/products": [],
      "GET /api/health": { status: "ok", version: "0.7.0", llm_provider: "fake", database: "ok", meta_feedback: "off" },
    });
    wrap(<Settings />);
    await waitFor(() => expect(screen.getAllByText("Only an admin can change these.").length).toBe(5));
    for (const fieldset of document.querySelectorAll("fieldset")) {
      if (fieldset.closest("section")?.textContent?.includes("Only an admin")) expect(fieldset).toBeDisabled();
    }
  });
});


const stats = (over: Record<string, unknown> = {}) => ({
  user_id: "u-ravi",
  name: "Ravi",
  email: "ravi@shop.in",
  is_active: true,
  open_leads: 3,
  limit: 15,
  received: 4,
  received_from_admin: 3,
  received_from_own_link: 1,
  own_link_qualified: 1,
  won: 2,
  lost: 1,
  win_rate_pct: 66.7,
  reply: { replied: 3, waiting: 1, median_minutes: 4, within_5_min_pct: 66.7, within_60_min_pct: 100 },
  credits: 37,
  credits_all_time: 120,
  rank: 1,
  ...over,
});
const policy = { version: 1, reversal_window_days: 30, rules: [{ rule: "won", points: "+20", title: "Sale", explanation: "A lead you own is marked Bought." }] };

describe("performance pages", () => {
  it("a salesperson sees their credits, statement, rules and own link", async () => {
    serve({
      "GET /api/auth/me": person("salesperson"),
      "GET /api/performance/me?days=30": {
        days: 30,
        person: stats(),
        ranked_among: 3,
        statement: [
          { entry_id: "e2", created_at: "2026-12-02T10:00:00Z", lead_id: "L1", rule: "won", points: 20, reason: "Sale: Asha", reverses_entry_id: null, policy_version: 1 },
          { entry_id: "e1", created_at: "2026-12-01T10:00:00Z", lead_id: "L2", rule: "reversal", points: -20, reason: "Sale undone: Kumar", reverses_entry_id: "e0", policy_version: 1 },
        ],
      },
      "GET /api/credits/policy": policy,
      "GET /api/performance/me/referral": { code: "K7MQ2X", link: null, message: "Hi! (Ref: K7MQ2X)", note: "Ask your admin to set the number." },
    });
    wrap(<Performance />);
    expect(await screen.findByTestId("credits")).toHaveTextContent("37");
    expect(screen.getByText(/Rank 1 of 3/)).toBeInTheDocument();
    expect(screen.getByText("Sale: Asha").closest("a")).toHaveAttribute("href", "/leads/L1");
    expect(screen.getByText("-20")).toHaveClass("text-danger");
    expect(await screen.findByTestId("referral-code")).toHaveTextContent("K7MQ2X");
    expect(await screen.findByText("How credits work")).toBeInTheDocument();
  });

  it("an admin sees everyone ranked and the queue", async () => {
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/performance/team?days=30": {
        days: 30,
        people: [stats(), stats({ user_id: "u-priya", name: "Priya", credits: 10, rank: 2, open_leads: 15, limit: 15 })],
        queue: { unassigned_open: 4, oldest_waiting_minutes: 130, assigned_in_period: 9, median_minutes_to_assign: 12 },
        totals: { won: 4, received: 8, open_leads: 18, credits: 47 },
      },
      "GET /api/credits/policy": policy,
    });
    wrap(<TeamPerformance />);
    const rows = await screen.findAllByRole("row");
    expect(within(rows[1]).getByRole("link", { name: "Ravi" })).toHaveAttribute("href", "/performance/u-ravi");
    expect(within(rows[2]).getByText("15 / 15")).toHaveClass("text-hot"); // at the limit
    expect(screen.getByText("Oldest waiting 2 h 10 min")).toBeInTheDocument();
  });
});

describe("Alerts page", () => {
  it("shows a lead given to you, and never breaks on a kind it doesn't know", async () => {
    const { Alerts } = await import("./Alerts");
    const alert = (kind: string, title: string) => ({
      notification_id: kind, lead_id: "L1", kind, title, body: "Meena gave you this lead.", status: "logged",
      channels_sent: [], error: null, created_at: "2026-12-02T10:00:00Z", sent_at: null, read_at: null,
    }); // prettier-ignore
    serve({
      "GET /api/auth/me": person("salesperson"),
      "GET /api/notifications": [alert("lead_assigned", "📥 New lead for you: Asha"), alert("something_new", "🆕 Future alert")],
    });
    wrap(<Alerts />);
    expect(await screen.findByText("New lead for you: Asha")).toBeInTheDocument();
    expect(screen.getByText("Given to you")).toBeInTheDocument();
    expect(screen.getByText("Future alert")).toBeInTheDocument();
  });
});
