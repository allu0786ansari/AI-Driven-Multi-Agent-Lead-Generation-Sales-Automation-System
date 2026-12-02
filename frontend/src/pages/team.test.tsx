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
import { Settings } from "./Settings";
import { Team, type Member } from "./Team";

const ALL: Permission[] = [
  "leads.view", "leads.work", "leads.erase", "catalog.view", "catalog.manage", "templates.view", "nurture.view",
  "nurture.run", "settings.view", "settings.manage", "analytics.view", "costs.view", "system.view", "team.manage",
  "audit.view", "notifications",
]; // prettier-ignore
const SALES: Permission[] = ["leads.view", "leads.work", "catalog.view", "templates.view", "nurture.view", "settings.view", "analytics.view", "notifications"];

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

  it("a salesperson does not see Team or Activity", async () => {
    serve({ ...common, "GET /api/auth/me": person("salesperson") });
    wrap(<Shell live="live" />);
    expect(await screen.findByText("Ravi")).toBeInTheDocument();
    expect(screen.getByText(/Salesperson/)).toBeInTheDocument();
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    expect(within(nav).queryByText("Team")).toBeNull();
    expect(within(nav).queryByText("Activity")).toBeNull();
    expect(within(nav).getByText("Leads")).toBeInTheDocument();
  });

  it("an admin does", async () => {
    serve({ ...common, "GET /api/auth/me": person("admin") });
    wrap(<Shell live="live" />);
    const nav = screen.getAllByRole("navigation", { name: "Main" })[0];
    expect(await within(nav).findByText("Team")).toBeInTheDocument();
    expect(within(nav).getByText("Activity")).toBeInTheDocument();
  });
});

describe("Settings for a salesperson", () => {
  it("are shown but cannot be changed", async () => {
    serve({
      "GET /api/auth/me": person("salesperson"),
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
      "GET /api/products": [],
      "GET /api/health": { status: "ok", version: "0.7.0", llm_provider: "fake", database: "ok", meta_feedback: "off" },
    });
    wrap(<Settings />);
    await waitFor(() => expect(screen.getAllByText("Only an admin can change these.").length).toBe(4));
    for (const fieldset of document.querySelectorAll("fieldset")) {
      if (fieldset.closest("section")?.textContent?.includes("Only an admin")) expect(fieldset).toBeDisabled();
    }
  });
});
