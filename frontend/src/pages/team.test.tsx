import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Shell } from "../components/shell";
import { Performance, TeamPerformance } from "./Performance";
import { Settings } from "./Settings";
import { Team } from "./Team";
import { member, person, SALES, serve, signedIn, wrap, wrapAt } from "./testkit";

signedIn();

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
      "GET /api/team/email": { can_email: false, live: false, test_mailbox: false }, // no email: a temporary password
      "GET /api/team": [],
      "POST /api/team": {
        member: member({ user_id: "u-new", email: "priya@shop.in", name: "Priya", must_change_password: true }),
        temporary_password: "k7mq-x2fa-9hte",
      },
    });
    wrap(<Team />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a person" }));
    await userEvent.type(screen.getByLabelText("Name"), "Priya");
    await userEvent.type(screen.getByLabelText(/^Email/), "priya@shop.in");
    await userEvent.click(screen.getByRole("button", { name: "Add and make a password" }));
    expect(await screen.findByTestId("temporary-password")).toHaveTextContent("k7mq-x2fa-9hte");
    expect(screen.getByText("Give these to Priya")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ email: "priya@shop.in", name: "Priya", role: "salesperson", method: "password" });
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByTestId("temporary-password")).toBeNull();
  });
});

describe("Team page, Week 13: invitations by email", () => {
  it("invites by email by default when email works, and nothing secret is shown", async () => {
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/team/email": { can_email: true, live: true, test_mailbox: false },
      "GET /api/team": [],
      "POST /api/team": { member: member({ user_id: "u-new", email: "priya@gmail.com", name: "Priya", invited: true }), temporary_password: null, invited: true },
    });
    wrap(<Team />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a person" }));
    await userEvent.type(screen.getByLabelText("Name"), "Priya");
    await userEvent.type(screen.getByLabelText(/^Email/), "priya@gmial.com");
    await userEvent.click(await screen.findByRole("button", { name: "priya@gmail.com" })); // "Did you mean ...?"
    await userEvent.click(await screen.findByRole("button", { name: "Add and send invitation" }));
    expect(await screen.findByText("Invitation sent to priya@gmail.com")).toBeInTheDocument();
    expect(screen.queryByTestId("temporary-password")).toBeNull();
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ email: "priya@gmail.com", method: "invite" });
  });

  it("a bad email can't be sent and says why", async () => {
    serve({ "GET /api/auth/me": person("admin"), "GET /api/team/email": { can_email: true, live: true, test_mailbox: false }, "GET /api/team": [] });
    wrap(<Team />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a person" }));
    const box = screen.getByLabelText(/^Email/);
    await userEvent.type(box, "priya@shop");
    await userEvent.tab();
    expect(await screen.findByText("The part after @ should look like gmail.com or shop.co.in")).toBeInTheDocument();
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: "Add and send invitation" })).toBeDisabled();
  });

  it("shows open invitations with send again, and offers a reset code by email", async () => {
    const soon = new Date(Date.now() + 50 * 3600_000).toISOString();
    const calls = serve({
      "GET /api/auth/me": person("admin"),
      "GET /api/team/email": { can_email: true, live: true, test_mailbox: false },
      "GET /api/team": [
        member({ user_id: "u-new", email: "kiran@shop.in", name: "Kiran", invited: true, invite_expires_at: soon }),
        member({ user_id: "u-ravi", email: "ravi@shop.in", name: "Ravi" }),
      ],
      "POST /api/team/u-new/invite": member({ user_id: "u-new", email: "kiran@shop.in", invited: true, invite_expires_at: soon }),
      "POST /api/team/u-ravi/reset-password": { member: member({ user_id: "u-ravi", email: "ravi@shop.in", name: "Ravi" }), temporary_password: null, emailed: true },
    });
    wrap(<Team />);
    const rows = await screen.findAllByRole("row");
    expect(within(rows[1]).getByText("Invited · link works 2 more days")).toBeInTheDocument();
    expect(within(rows[1]).queryByRole("button", { name: /reset code/ })).toBeNull();
    await userEvent.click(within(rows[1]).getByRole("button", { name: "Send again" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/team/u-new/invite")).toBe(true));
    await userEvent.click(await within(rows[2]).findByRole("button", { name: "Email a reset code" }));
    expect(await screen.findByText("Reset code sent to ravi@shop.in")).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/team/u-ravi/reset-password")?.body).toEqual({ method: "email" });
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

const SETTINGS_MOCKS = {
  "GET /api/settings/qualification": { questions: [], weights: { product: 20 }, bulk_threshold: 3, hot_threshold: 70, warm_threshold: 40 },
  "GET /api/settings/nurture": { enabled: true, steps: [{ template: "nurture_followup_1", after_days: 2, params: [] }], offer_text: "", max_per_lead: 6, max_quiet_days: 30, send_from_hour: 10, send_until_hour: 19 },
  "GET /api/templates": { source: "settings", error: null, problems: [], templates: [] },
  "GET /api/nurture/upcoming": { upcoming: [], not_planned: {}, sent_last_7_days: 0 },
  "GET /api/settings/content-products": { links: {} },
  "GET /api/settings/assignment": { max_open_leads: 15, work_from_hour: 10, work_until_hour: 19 },
  "GET /api/settings/business": { business_name: "Sharma Kitchen", product_category: "Kitchen" },
  "GET /api/settings/messaging": {
    reply_max_words: 90, template_language: "en", lead_form_template: "lead_form_welcome", lead_form_optin_field: "whatsapp_opt_in",
    lead_form_product_field: "product_interest", lead_form_optin_wording: "Yes, WhatsApp me.", comment_public_reply: true,
    comment_public_reply_text: "Sent you a message!", comment_hide_spam: true,
  },
  "GET /api/settings/templates": { templates: [{ name: "lead_form_welcome", language: "en", category: "marketing", body: "Hi {{1}}, {{2}}" }] },
  "GET /api/settings/rates": { marketing: "0.8631", utility: "0.12", service: "0.12", currency: "INR", note: "" },
  "GET /api/settings/alerts": { admins_copy: [], shop_address: "all" },
  "GET /api/me/alerts": { email_on: true, telegram_chat_id: "", kinds: [], email: "x@shop.in", mode: "log", channels: ["email", "telegram"] },
  "GET /api/team": [],
  "GET /api/products": [],
  "GET /api/health": { status: "ok", version: "0.9.0", llm_provider: "fake", database: "ok", meta_feedback: "off" },
}; // prettier-ignore

describe("Settings without settings.manage", () => {
  for (const section of ["business", "scoring", "leads", "follow-ups", "replies", "prices", "alerts", "links"]) {
    it(`shows ${section} read-only`, async () => {
      serve({ "GET /api/auth/me": { ...person("salesperson"), permissions: [...SALES, "settings.view"] }, ...SETTINGS_MOCKS });
      wrapAt(`/settings/${section}`, "/settings/:section?", <Settings />);
      await waitFor(() => expect(screen.getAllByText("Only an admin can change these.").length).toBeGreaterThan(0));
      for (const fieldset of document.querySelectorAll("fieldset")) {
        if (fieldset.closest("section")?.textContent?.includes("Only an admin")) expect(fieldset).toBeDisabled();
      }
    });
  }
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
