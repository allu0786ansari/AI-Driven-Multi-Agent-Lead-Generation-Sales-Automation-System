import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Notification } from "../lib/types";
import { Account } from "./Account";
import { Audit, type AuditEntry } from "./Audit";
import { Alerts, deliveryText } from "./Alerts";
import { Products } from "./Products";
import { Settings } from "./Settings";
import { Team } from "./Team";
import { member, person, serve, signedIn, wrap, wrapAt } from "./testkit";

signedIn();

const rates = { marketing: "0.8631", utility: "0.12", service: "0.12", currency: "INR", note: "" };

describe("Settings sections (Week 9)", () => {
  it("opens on Business, moves between sections and saves a whole section", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/settings/business": { business_name: "Sharma Kitchen", product_category: "Kitchen" },
      "GET /api/settings/rates": rates,
      "PUT /api/settings/rates": (_u: string, init?: RequestInit) => JSON.parse(String(init?.body)),
    });
    wrapAt("/settings", "/settings/:section?", <Settings />);
    expect(await screen.findByLabelText("Business name")).toHaveValue("Sharma Kitchen");
    const nav = screen.getByRole("navigation", { name: "Settings sections" });
    expect(within(nav).getByRole("link", { name: "Business" })).toHaveAttribute("aria-current", "page");
    await user.click(within(nav).getByRole("link", { name: "Message prices" }));
    const marketing = await screen.findByLabelText("Marketing template (₹)");
    expect(screen.getByRole("button", { name: "Save prices" })).toBeDisabled();
    await user.clear(marketing);
    await user.type(marketing, "0.95");
    await user.click(screen.getByRole("button", { name: "Save prices" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ ...rates, marketing: "0.95" });
  });

  it("warns about templates that would make sends fail", async () => {
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/templates": {
        source: "settings",
        error: null,
        problems: ['Follow-up 3 (after 10 days) uses "nurture_last_check", which is not in the template list.'],
        templates: [{ name: "lead_form_welcome", language: "en", category: "marketing", status: "not checked", body: "Hi {{1}}, {{2}}", param_count: 2, used_for: ["Lead form welcome"] }],
      },
      "GET /api/settings/templates": { templates: [{ name: "lead_form_welcome", language: "en", category: "marketing", body: "Hi {{1}}, {{2}}" }] },
    });
    wrapAt("/settings/templates", "/settings/:section?", <Settings />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Messages using these will fail");
    expect(alert).toHaveTextContent("nurture_last_check");
    expect(screen.getByRole("cell", { name: "Lead form welcome" })).toBeInTheDocument();
    expect(screen.getByLabelText("Text of lead_form_welcome")).toHaveValue("Hi {{1}}, {{2}}");
  });
});

describe("Team page: sign-in lockout", () => {
  it("shows a locked person and unlocks them", async () => {
    const user = userEvent.setup();
    const locked = member({ user_id: "u-ravi", email: "ravi@shop.in", name: "Ravi", locked_until: new Date(Date.now() + 15 * 60_000).toISOString(), failed_sign_ins: 5 });
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/team": [locked],
      "POST /api/team/u-ravi/unlock": { ...locked, locked_until: null, failed_sign_ins: 0 },
    });
    wrap(<Team />);
    expect(await screen.findByText(/Locked until \d{1,2}:\d{2}.* after 5 wrong passwords/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Unlock" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/team/u-ravi/unlock")).toBe(true));
  });
});

describe("Alerts: who got it", () => {
  const n = (over: Partial<Notification>): Notification => ({
    notification_id: "n1", lead_id: "l1", kind: "hot_lead", title: "Hot", body: "", status: "sent", channels_sent: [], error: null,
    created_at: "2026-12-04T10:00:00Z", sent_at: null, read_at: null, ...over,
  }); // prettier-ignore
  it("names the people and channels, never addresses", () => {
    expect(
      deliveryText(
        n({
          sent_to: [
            { to: "Ravi", channel: "email", status: "sent", error: null },
            { to: "Shop address", channel: "telegram", status: "failed", error: "telegram: 401" },
          ],
        }),
      ),
    ).toBe("Email to Ravi, Telegram to Shop address (failed)");
    expect(deliveryText(n({ status: "logged", sent_to: [{ to: "Meena", channel: "email", status: "logged", error: null }] }))).toBe(
      "Email to Meena (test mode, not sent)",
    );
    expect(deliveryText(n({ status: "logged", sent_to: [] }))).toBe("Shown here only");
    expect(deliveryText(n({ status: "sent", channels_sent: ["email"] }))).toBe("Also sent by email"); // alerts from before Week 9
  });
});

describe("Your alerts (You page)", () => {
  it("saves your choices and sends a test", async () => {
    const user = userEvent.setup();
    const prefs = { email_on: true, telegram_chat_id: "", kinds: ["hot_lead", "handoff", "customer_replied", "message_failed", "lead_assigned"], email: "ravi@shop.in", mode: "log", channels: ["email", "telegram"] };
    const calls = serve({
      "GET /api/auth/me": person("salesperson"),
      "GET /api/me/alerts": prefs,
      "PUT /api/me/alerts": (_u: string, init?: RequestInit) => ({ ...prefs, ...JSON.parse(String(init?.body)) }),
      "POST /api/me/alerts/test": [
        { channel: "email", result: "logged", error: "Alerts are in log mode (ALERTS_MODE=log)." },
        { channel: "telegram", result: "logged", error: null },
      ],
    });
    wrap(<Account />);
    expect(await screen.findByText("ravi@shop.in", { selector: "span" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Telegram chat ID"), "5551234");
    await user.click(screen.getByLabelText("A customer writes while a person is handling them"));
    expect(screen.getByRole("button", { name: "Send me a test" })).toBeDisabled(); // save first
    await user.click(screen.getByRole("button", { name: "Save alerts" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      email_on: true,
      telegram_chat_id: "5551234",
      kinds: ["hot_lead", "handoff", "message_failed", "lead_assigned"],
    });
    await user.click(await screen.findByRole("button", { name: "Send me a test" }));
    expect(await screen.findByText(/Telegram:/)).toHaveTextContent("written to the server log (test mode)");
  });
});

describe("Products: import a catalog file", () => {
  it("previews the file, then imports it", async () => {
    const user = userEvent.setup();
    const preview = {
      ok: true, applied: false, created: 1, updated: 1, unchanged: 3, errors: 0,
      rows: [
        { row: 2, sku: "AF-6L", action: "update", changes: ["price"], errors: [] },
        { row: 3, sku: "NEW-1", action: "create", changes: [], errors: [] },
        { row: 4, sku: "K-1", action: "unchanged", changes: [], errors: [] },
      ],
    }; // prettier-ignore
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/products": [],
      "POST /api/products/import?apply=false": preview,
      "POST /api/products/import?apply=true": { ...preview, applied: true },
    });
    wrap(<Products />);
    await screen.findByRole("button", { name: "Import" });
    const file = new File(["sku,name,category,price\nNEW-1,Iron,Irons,999\n"], "catalog.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("Catalog file to import"), { target: { files: [file] } });
    const dialog = await screen.findByRole("dialog", { name: "Import catalog" });
    expect(await within(dialog).findByText("1 new, 1 changed, 3 the same.", { exact: false })).toBeInTheDocument();
    expect(within(dialog).getByText("Changed: price")).toBeInTheDocument();
    expect(within(dialog).queryByText("K-1")).toBeNull(); // unchanged rows aren't listed
    await user.click(within(dialog).getByRole("button", { name: "Import" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/products/import?apply=true")).toBe(true));
    expect(calls.find((c) => c.url === "/api/products/import?apply=true")?.body).toBeInstanceOf(FormData);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("can't import a file with errors", async () => {
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/products": [],
      "POST /api/products/import?apply=false": {
        ok: false, applied: false, created: 0, updated: 0, unchanged: 0, errors: 1,
        rows: [{ row: 3, sku: "BAD-1", action: "error", changes: [], errors: ["price: Input should be greater than 0"] }],
      },
    }); // prettier-ignore
    wrap(<Products />);
    await screen.findByRole("button", { name: "Import" });
    fireEvent.change(screen.getByLabelText("Catalog file to import"), { target: { files: [new File(["x"], "c.csv")] } });
    const dialog = await screen.findByRole("dialog", { name: "Import catalog" });
    expect(await within(dialog).findByText(/Error: price: Input should be greater than 0/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Import" })).toBeDisabled();
  });

  it("is not offered to salespeople, who can still export", async () => {
    serve({ "GET /api/auth/me": person("salesperson"), "GET /api/products": [] });
    wrap(<Products />);
    expect(await screen.findByRole("button", { name: "Export" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
  });
});

describe("Audit log (Week 10)", () => {
  const entry = (over: Partial<AuditEntry>): AuditEntry => ({
    audit_id: "a1", created_at: new Date().toISOString(), actor: "owner@shop.in", actor_user_id: "u-admin",
    action: "lead.assigned", target_type: "lead", target_id: "L1", detail: { to: "Ravi" }, ip: "1.2.3.4",
    seq: 12, category: "leads", label: "Lead given out", target_name: "Kiran's lead",
    summary: "owner@shop.in gave Kiran's lead to Ravi", ...over,
  }); // prettier-ignore
  const meta = { categories: [{ key: "leads", label: "Leads" }, { key: "sign_in", label: "Sign-ins" }], actions: [], people: [{ user_id: "u-ravi", name: "Ravi" }] };
  const intact = { intact: true, checked: 12, unsealed: 0, head_seq: 12, head_hash: "ab".repeat(32), problem: null, problem_seq: null, problem_audit_id: null };

  it("shows entries in plain words and filters them", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/audit/meta": meta,
      "GET /api/audit/verify": intact,
      "GET /api/audit?": [entry({})],
    });
    wrapAt("/audit", "/audit", <Audit />);
    expect(await screen.findByText("owner@shop.in gave Kiran's lead to Ravi")).toBeInTheDocument();
    expect(screen.getByTestId("chain-status")).toHaveTextContent("Intact: 12 entries checked, latest #12.");
    await user.selectOptions(screen.getByLabelText("What"), "sign_in");
    await waitFor(() => expect(calls.some((c) => c.url.includes("category=sign_in"))).toBe(true));
    await user.selectOptions(screen.getByLabelText("Who"), "u-ravi");
    await waitFor(() => expect(calls.some((c) => c.url.includes("actor_user_id=u-ravi"))).toBe(true));
    await user.click(screen.getByText("owner@shop.in gave Kiran's lead to Ravi"));
    await user.click(screen.getByRole("button", { name: "Everything about Kiran's lead" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("target_id=L1"))).toBe(true));
    expect(await screen.findByText("About Kiran's lead")).toBeInTheDocument();
  });

  it("warns loudly when the chain is broken", async () => {
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/audit/meta": meta,
      "GET /api/audit/verify": { ...intact, intact: false, checked: 6, problem: "Entry #7 was changed after it was recorded.", problem_seq: 7, problem_audit_id: "a7" },
      "GET /api/audit?": [entry({ audit_id: "a7", seq: 7 })],
    });
    wrapAt("/audit", "/audit", <Audit />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The audit log was changed outside the dashboard");
    expect(alert).toHaveTextContent("Entry #7 was changed after it was recorded. Entries before that (6) are intact.");
  });

  it("pages back with Show older", async () => {
    const user = userEvent.setup();
    const page1 = Array.from({ length: 50 }, (_, i) => entry({ audit_id: `p${i}`, summary: `entry ${i}`, created_at: new Date(Date.now() - i * 1000).toISOString() }));
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/audit/meta": meta,
      "GET /api/audit/verify": intact,
      "GET /api/audit?limit=50&before=": [entry({ audit_id: "old", summary: "the oldest one" })],
      "GET /api/audit?": page1,
    });
    wrapAt("/audit", "/audit", <Audit />);
    await user.click(await screen.findByRole("button", { name: "Show older" }));
    expect(await screen.findByText("the oldest one")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes(`before=${encodeURIComponent(page1[49].created_at)}`))).toBe(true);
  });
});

describe("Running it (Week 11)", () => {
  const status = {
    status: "degraded",
    version: "0.11.0",
    env: "production",
    started_at: "2026-12-05T08:00:00+05:30",
    checks: [
      { key: "database", label: "Database", status: "ok", detail: "Working" },
      { key: "offsite", label: "Off-site copy", status: "bad", detail: "Failing: the off-site folder does not exist" },
    ],
    setup: [{ level: "warning", key: "HEALTHCHECK_PING_URL", text: "No uptime monitor (HEALTHCHECK_PING_URL)" }],
    errors: [{ at: "2026-12-05T03:00:00Z", where: "app.outbox", message: "send failed for +91***10", trace_id: "abc123" }],
  };

  it("shows each check, what to set up and the newest errors", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/system/status?deep=true": {
        ...status,
        checks: [...status.checks, { key: "model", label: "AI model", status: "ok", detail: "llama3.1:8b answered in 2.1 s" }],
      },
      "GET /api/system/status": status,
      "GET /api/meta-events": { enabled: false, counts_by_status: {} },
    });
    wrapAt("/settings/system", "/settings/:section?", <Settings />);
    const checks = await screen.findByRole("list", { name: "Checks" });
    const offsite = checks.querySelector('[data-check="offsite"]');
    expect(offsite).toHaveTextContent("Off-site copy - Problem");
    expect(offsite).toHaveTextContent("the off-site folder does not exist");
    expect(screen.getByText("Needs attention")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Setup" })).getByText(/No uptime monitor/)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Errors" })).getByText("send failed for +91***10")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check the AI model" }));
    expect(await screen.findByText("llama3.1:8b answered in 2.1 s")).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/system/status?deep=true")).toBe(true);
  });

  it("previews and saves how long customer data is kept", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/settings/retention": { erase_inactive_after_months: null, keep_buyers: true, webhook_events_days: 90 },
      "POST /api/system/retention-preview": (_u: string, init?: RequestInit) =>
        JSON.parse(String(init?.body)).erase_inactive_after_months ? { customers_to_erase: 7, webhook_events_to_delete: 40 } : { customers_to_erase: 0, webhook_events_to_delete: 40 },
      "PUT /api/settings/retention": (_u: string, init?: RequestInit) => JSON.parse(String(init?.body)),
    });
    wrapAt("/settings/customer-data", "/settings/:section?", <Settings />);
    expect(await screen.findByTestId("retention-preview")).toHaveTextContent("erases 0 customers and deletes 40 raw messages");
    await user.selectOptions(screen.getByLabelText("Erase customers with no activity"), "on");
    expect(await screen.findByTestId("retention-preview")).toHaveTextContent("erases 7 customers");
    const months = screen.getByLabelText("Months");
    await user.clear(months);
    await user.type(months, "18");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ erase_inactive_after_months: 18, keep_buyers: true, webhook_events_days: 90 });
  });

  it("signs out on every device from the account page", async () => {
    const user = userEvent.setup();
    const calls = serve({
      "GET /api/auth/me": person("salesperson"),
      "GET /api/me/alerts": { email_on: true, telegram_chat_id: "", kinds: [], email: "ravi@shop.in", mode: "log", channels: [] },
      "POST /api/auth/logout-everywhere": {},
      "GET /api/auth/sessions": [],
    });
    wrap(<Account />);
    await user.click(await screen.findByRole("button", { name: "Sign out everywhere, this one too" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/auth/logout-everywhere")).toBe(true));
  });

  it("labels system alerts and links them to the System page", async () => {
    const n = { notification_id: "n1", lead_id: null, kind: "system", title: "⚙️ Off-site backup failed", body: "The copy failed", status: "sent", channels_sent: ["email"], error: null, read_at: null, created_at: "2026-12-05T03:00:00Z", sent_to: [] };
    serve({ "GET /api/auth/me": person("admin"), "GET /api/notifications": [n] });
    wrap(<Alerts />);
    const title = await screen.findByText("Off-site backup failed");
    expect(title.closest("a")).toHaveAttribute("href", "/settings/system");
    expect(screen.getByText("System")).toBeInTheDocument();
  });
});

describe("Go-live readiness (Week 12)", () => {
  it("runs the go-live checklist and groups what to fix", async () => {
    const user = userEvent.setup();
    serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/system/golive": {
        ready: false,
        checked_at: "2026-12-06T10:00:00Z",
        counts: { ok: 1, warn: 0, bad: 1, skip: 0 },
        items: [
          { area: "Meta", key: "templates", label: "WhatsApp templates", status: "bad", detail: 'Lead form welcome uses "lead_form_welcome", which Meta has not approved (PENDING).', fix: "Settings -> WhatsApp templates." },
          { area: "Server", key: "reachable", label: "Reachable from the internet", status: "ok", detail: "https://desk.shop.in answers as this server", fix: "" },
        ],
      },
    });
    wrapAt("/settings/go-live", "/settings/:section?", <Settings />);
    await user.click(await screen.findByRole("button", { name: "Run the checks" }));
    expect(await screen.findByTestId("golive-verdict")).toHaveTextContent("Not ready yet: 1 to fix.");
    const meta = screen.getByRole("list", { name: "Meta" });
    expect(meta).toHaveTextContent("WhatsApp templates - Fix this");
    expect(meta).toHaveTextContent("Settings -> WhatsApp templates.");
    expect(screen.getByRole("list", { name: "Server" })).not.toHaveTextContent("Settings ->");
  });

  it("saves the figures from before automation", async () => {
    const user = userEvent.setup();
    const empty = { measured_from: null, measured_to: null, first_response_minutes: null, reply_rate_pct: null, conversion_pct: null, cost_per_qualified_lead_inr: null, leads_per_month: null, notes: "" };
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/settings/baseline": empty,
      "PUT /api/settings/baseline": (_u: string, init?: RequestInit) => JSON.parse(String(init?.body)),
    });
    wrapAt("/settings/before", "/settings/:section?", <Settings />);
    await user.type(await screen.findByLabelText("Median first reply (minutes)"), "180");
    await user.type(screen.getByLabelText("Leads who buy (%)"), "4.5");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ ...empty, first_response_minutes: 180, conversion_pct: 4.5 });
  });

  it("explains how to get notifications on a phone that can't show them here", async () => {
    serve({
      "GET /api/auth/me": person("salesperson"),
      "GET /api/me/alerts": { email_on: true, push_on: true, telegram_chat_id: "", kinds: [], email: "ravi@shop.in", mode: "log", channels: [] },
      "GET /api/me/push": { public_key: "BKey", devices: [{ subscription_id: "d1", label: "Chrome on Android", created_at: "2026-12-05T10:00:00Z", last_ok_at: null, last_error: null }] },
    });
    wrap(<Account />);
    expect(await screen.findByText(/This browser can't show notifications/)).toBeInTheDocument(); // jsdom has no push
    expect(await screen.findByRole("list", { name: "Your devices" })).toHaveTextContent("Chrome on Android");
    expect(screen.getByLabelText(/Notifications on my phones and computers/)).toBeChecked();
  });
});
