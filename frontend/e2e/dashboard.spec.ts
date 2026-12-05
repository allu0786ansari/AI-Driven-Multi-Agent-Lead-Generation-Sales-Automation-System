import { createHmac } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";

// Needs a backend loaded with `python -m scripts.simulate demo` (see playwright.config.ts).
const EMAIL = process.env.E2E_EMAIL ?? "owner@store.test";
const PASSWORD = process.env.E2E_PASSWORD ?? "sandbox-pass-123";
const SECRET = process.env.E2E_META_APP_SECRET ?? "sandbox-secret";
const SHOTS = "e2e/screenshots";

test.describe.configure({ mode: "serial" });

/** Settings opens on Business (Week 9); the other sections are in its own list. */
async function openSettings(page: Page, section: string) {
  await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Settings" }).click();
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("link", { name: section }).click();
}

async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel(/^Email/).fill(EMAIL);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  // Week 14: an admin starts on the Overview; these tests start from the leads.
  await expect(page).toHaveURL(/\/overview/);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.goto("/leads");
  await expect(page).toHaveURL(/\/leads/);
}

/** A WhatsApp message signed like Meta signs it. */
async function customerWrites(page: Page, phone: string, name: string, text: string) {
  const body = JSON.stringify({
    object: "whatsapp_business_account",
    entry: [
      {
        id: "200000000000001",
        changes: [
          {
            field: "messages",
            value: {
              messaging_product: "whatsapp",
              metadata: { display_phone_number: "919000000001", phone_number_id: "300000000000001" },
              contacts: [{ profile: { name }, wa_id: phone }],
              messages: [{ from: phone, id: `wamid.E2E${Date.now()}`, timestamp: String(Math.floor(Date.now() / 1000)), type: "text", text: { body: text } }],
            },
          },
        ],
      },
    ],
  });
  const signature = "sha256=" + createHmac("sha256", SECRET).update(body).digest("hex");
  const resp = await page.request.post("/webhooks/whatsapp", {
    data: body,
    headers: { "Content-Type": "application/json", "X-Hub-Signature-256": signature },
  });
  expect(resp.ok()).toBeTruthy();
}

test("sign-in rejects a wrong password with a clear message", async ({ page }) => {
  await page.goto("/leads");
  await expect(page).toHaveURL(/\/login/); // signed out: sent to sign-in
  await page.screenshot({ path: `${SHOTS}/01-login.png` });
  await page.getByLabel(/^Email/).fill(EMAIL);
  await page.getByLabel("Password", { exact: true }).fill("wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("Incorrect email or password");
});

test("inbox shows who needs a person first", async ({ page }) => {
  await signIn(page);
  const list = page.getByRole("region", { name: "Leads" });
  await expect(list.getByRole("tab", { name: /Needs you/ })).toHaveAttribute("aria-selected", "true");
  await expect(list.getByRole("link", { name: /meena\.cooks/ })).toBeVisible();
  await expect(list.getByRole("link", { name: /Lakshmi R/ })).toBeVisible();
  await expect(list.getByRole("link", { name: /Rahul Sharma/ })).toBeVisible();
  await expect(list.getByRole("link", { name: /Vikram Nair/ })).toHaveCount(0); // assistant is handling him
  await list.getByRole("tab", { name: /Open/ }).click();
  await expect(list.getByRole("link", { name: /Vikram Nair/ })).toBeVisible();
  await expect(list.getByRole("link", { name: /promo_deals/ })).toHaveCount(0); // spam never becomes a lead
  await page.screenshot({ path: `${SHOTS}/02-inbox-open.png` });
  await list.getByLabel("Search leads").fill("arjun");
  await expect(list.getByRole("link")).toHaveCount(1);
});

test("a hot lead: read, take over, reply, hand back, mark as bought", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /meena\.cooks/ }).click();
  const convo = page.getByRole("region", { name: "Conversation" });
  await expect(convo.getByText("Commented on a post")).toBeVisible();
  await expect(convo.getByText("Private reply to their comment, by the assistant")).toBeVisible();
  const details = page.getByRole("complementary", { name: "Lead details" });
  await expect(details.getByLabel(/Score \d+, Hot/)).toBeVisible();
  await expect(details.getByText("Coimbatore", { exact: true })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/03-lead-hot.png` });
  await details.getByRole("button", { name: "Yes", exact: true }).click(); // "Is this lead really hot?"
  await expect(details.getByText("You confirmed this lead is hot.")).toBeVisible();

  await page.getByRole("button", { name: "Take over" }).click();
  await expect(page.getByText("You're handling this conversation.", { exact: false }).first()).toBeVisible();
  await page.getByLabel("Your message").fill("Hi Meena, this is Ravi from the store. Both air fryers are ready - shall I book delivery for Thursday?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(convo.getByText("shall I book delivery for Thursday?", { exact: false })).toBeVisible();
  await expect(convo.getByText("Sent").last()).toBeVisible({ timeout: 15000 }); // the worker sent it
  await expect(page.getByLabel("Your message")).toHaveValue("");
  await page.screenshot({ path: `${SHOTS}/04-lead-replied.png` });

  await page.getByRole("button", { name: "Hand back to assistant" }).click();
  await expect(convo.getByText("You handed it back to the assistant")).toBeVisible();
  await page.getByLabel("Mark lead as").selectOption("converted");
  await expect(convo.getByText("You marked this lead as Bought")).toBeVisible();
  const list = page.getByRole("region", { name: "Leads" });
  await list.getByRole("tab", { name: /Closed/ }).click();
  await expect(list.getByRole("link", { name: /meena\.cooks/ })).toBeVisible();
});

test("a new handoff appears live, without reloading", async ({ page }) => {
  await signIn(page);
  await expect(page.getByText("Live", { exact: true })).toBeVisible();
  const phone = `9198${String(Date.now()).slice(-8)}`;
  await customerWrites(page, phone, "Kavya Iyer", "Can someone call me please? I want to order for my shop");
  const toast = page.getByRole("link", { name: /Needs a person: Kavya Iyer/ });
  await expect(toast).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole("region", { name: "Leads" }).getByRole("link", { name: /Kavya Iyer/ })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/05-live-alert.png` });
  await toast.click();
  await expect(
    page.getByRole("region", { name: "Conversation" }).getByText("Sure! A member of our team will contact you shortly."),
  ).toBeVisible();
  await page.getByRole("link", { name: "Alerts" }).click();
  await expect(page.getByRole("heading", { name: "Alerts" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/06-alerts.png` });
});

test("products: add one and check the assistant finds it", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Products" }).click();
  await page.getByRole("button", { name: "Add product" }).click();
  const form = page.getByRole("complementary", { name: "Edit product" });
  const sku = `TO-${Date.now() % 100000}`;
  await form.getByLabel("Name").fill("CrispToast 2-Slice Toaster");
  await form.getByLabel("Product code (SKU)").fill(sku);
  await form.getByLabel("Category").fill("Toasters");
  await form.getByLabel("Price (₹)").fill("1499");
  await form.getByLabel("Description").fill("Pop-up toaster with 7 browning levels.");
  await form.getByLabel("Details").fill("warranty_years: 1\nslots: 2");
  await form.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByRole("cell", { name: /CrispToast 2-Slice Toaster/ })).toBeVisible();
  await page.getByLabel("Customer message").fill("toaster kitne ka hai");
  await page.getByRole("button", { name: "Check" }).click();
  await expect(page.locator("ol li").first()).toContainText("CrispToast 2-Slice Toaster");
  await page.screenshot({ path: `${SHOTS}/07-products.png`, fullPage: true });
});

test("settings: change when a lead counts as hot", async ({ page }) => {
  await signIn(page);
  await openSettings(page, "Questions and scoring");
  await page.getByLabel("Hot from").fill("65");
  await page.getByRole("button", { name: "Save scoring and questions" }).click();
  await expect(page.getByText("Saved. New scores apply", { exact: false })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Hot from")).toHaveValue("65");
  await page.getByLabel("Hot from").fill("70");
  await page.getByRole("button", { name: "Save scoring and questions" }).click();
  await page.screenshot({ path: `${SHOTS}/08-settings.png` });
  await page.getByRole("link", { name: "Activity" }).click();
  await expect(page.getByRole("cell", { name: "Instagram comment" }).first()).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/09-activity.png` });
});

test("follow-ups: a quiet customer who agreed gets one, shown in the conversation", async ({ page }) => {
  await signIn(page);
  await openSettings(page, "Follow-ups");
  const planned = page.getByRole("heading", { name: "Planned next" }).locator("../..");
  await expect(planned.getByText("Arjun Mehta")).toBeVisible(); // said "Haan" to the opt-in question
  // Make the first follow-up due after ~9 seconds, at any hour, then check now.
  await page.getByLabel("Follow-up 1: days without a reply").fill("0.0001");
  await page.getByLabel("Send from (hour)").fill("0");
  await page.getByLabel("Until (hour)").fill("24");
  await page.getByRole("button", { name: "Save follow-ups" }).click();
  await expect(page.getByText("Saved. Every lead's next follow-up", { exact: false })).toBeVisible();
  await page.waitForTimeout(9000);
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText(/follow-ups? sent\./)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/10-settings-follow-ups.png`, fullPage: true });
  // back to the usual rules
  await page.getByLabel("Follow-up 1: days without a reply").fill("2");
  await page.getByLabel("Send from (hour)").fill("10");
  await page.getByLabel("Until (hour)").fill("19");
  await page.getByRole("button", { name: "Save follow-ups" }).click();
  await expect(page.getByRole("button", { name: "Save follow-ups" })).toBeDisabled();

  await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: /Leads/ }).click();
  const list = page.getByRole("region", { name: "Leads" });
  await list.getByRole("tab", { name: /All/ }).click();
  await list.getByRole("link", { name: /Arjun Mehta/ }).click();
  const convo = page.getByRole("region", { name: "Conversation" });
  await expect(convo.getByText("Follow-up after a quiet spell, sent automatically")).toBeVisible();
  await expect(convo.getByText(/Hi Arjun, just checking in about/)).toBeVisible(); // the template as the customer saw it
  await expect(convo.getByText("Can we send you offers and reminders on WhatsApp? Reply YES or NO.", { exact: false })).toBeVisible();
  const details = page.getByRole("complementary", { name: "Lead details" });
  await expect(details.getByText(/Agreed \(said yes in the chat/)).toBeVisible();
  await expect(details.getByText(/1 sent so far/)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/11-lead-follow-up.png` });
});

test("analytics: the period's numbers, with a chart you can read by keyboard", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByRole("heading", { name: "Analytics" })).toBeVisible();
  const chart = page.getByRole("img", { name: /New leads per day/ });
  await expect(chart).toBeVisible();
  await chart.focus();
  await page.keyboard.press("End");
  await page.keyboard.press("ArrowLeft");
  await expect(chart.getByText(/\d+ leads?/)).toBeVisible(); // tooltip for the focused day
  await expect(page.getByText("Follow-ups sent")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/12-analytics.png`, fullPage: true });
  await page.getByRole("radio", { name: "7 days" }).click();
  await expect(page.getByRole("radio", { name: "7 days" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("Last 7 days, Asia/Kolkata time.")).toBeVisible();
});

test("erase a customer's personal data on request", async ({ page }) => {
  await signIn(page);
  const list = page.getByRole("region", { name: "Leads" });
  await list.getByRole("tab", { name: /All/ }).click();
  await list.getByRole("link", { name: /Vikram Nair/ }).click();
  const details = page.getByRole("complementary", { name: "Lead details" });
  await details.getByRole("button", { name: "Erase personal data" }).click();
  await details.getByRole("button", { name: "Erase for good" }).click();
  await expect(page.getByRole("heading", { name: "Erased customer" })).toBeVisible();
  await expect(details.getByText(/Erased on/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Conversation" }).getByText("[erased]").first()).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/13-erased.png` });
});

test("team: an admin adds a salesperson, who chooses a password and sees only their pages", async ({ page, browser }) => {
  page.on("dialog", (d) => d.accept()); // "Deactivate …?" confirmations
  await signIn(page);
  await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Team" }).click();
  await page.getByRole("button", { name: "Add a person" }).click();
  const email = `ravi.${Date.now()}@store.test`;
  await page.getByLabel("Name").fill("Ravi E2E");
  await page.getByLabel(/^Email/).fill(email);
  await page.getByLabel(/Make a temporary password/).check(); // Week 13: an invitation is the default when email works
  await page.getByRole("button", { name: "Add and make a password" }).click();
  const temporary = (await page.getByTestId("temporary-password").textContent())!.trim();
  expect(temporary).toMatch(/^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$/); // Week 13: 16 characters
  await page.screenshot({ path: `${SHOTS}/15-team-added.png` });

  const ravi = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  await ravi.goto("/login");
  await ravi.getByLabel(/^Email/).fill(email);
  await ravi.getByLabel("Password", { exact: true }).fill(temporary);
  await ravi.getByRole("button", { name: "Sign in" }).click();
  await expect(ravi.getByRole("heading", { name: "Choose your password" })).toBeVisible();
  await ravi.getByLabel("Current password").fill(temporary);
  await ravi.getByLabel(/^New password/).fill("ravi-own-password");
  await ravi.getByLabel("Type it again").fill("ravi-own-password");
  await ravi.getByRole("button", { name: "Save and continue" }).click();
  await expect(ravi).toHaveURL(/\/leads/);
  const nav = ravi.getByRole("navigation", { name: "Main" }).first();
  await expect(nav.getByText("Ravi E2E")).toBeVisible();
  await expect(nav.getByRole("link", { name: "Team" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "Activity" })).toHaveCount(0);
  await ravi.goto("/products");
  await expect(ravi.getByRole("heading", { name: "Products" })).toBeVisible();
  await expect(ravi.getByRole("button", { name: "Add product" })).toHaveCount(0);
  await ravi.goto("/team"); // typed by hand: sent back to the leads
  await expect(ravi).toHaveURL(/\/leads/);
  await ravi.screenshot({ path: `${SHOTS}/16-salesperson-view.png` });

  await page.reload();
  const row = page.getByRole("row", { name: /Ravi E2E/ });
  await expect(row.getByText("Active")).toBeVisible();
  await row.getByRole("button", { name: "Deactivate" }).click();
  await expect(row.getByRole("button", { name: "Reactivate" })).toBeVisible();
  await ravi.goto("/alerts"); // signed out on the next request
  await expect(ravi).toHaveURL(/\/login/);
  await ravi.context().close();
});

test("week 8: own link, admin assignment, credits and performance", async ({ page, browser }) => {
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main" }).first();
  await nav.getByRole("link", { name: "Team" }).click();
  await page.getByRole("button", { name: "Add a person" }).click();
  const stamp = String(Date.now()).slice(-6);
  const name = `Asha ${stamp}`;
  const email = `asha.${stamp}@store.test`;
  await page.getByLabel("Name").fill(name);
  await page.getByLabel(/^Email/).fill(email);
  await page.getByLabel(/Make a temporary password/).check(); // Week 13: an invitation is the default when email works
  await page.getByRole("button", { name: "Add and make a password" }).click();
  const temporary = (await page.getByTestId("temporary-password").textContent())!.trim();

  // The salesperson's own space: My leads, My performance with their link.
  const asha = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  await asha.goto("/login");
  await asha.getByLabel(/^Email/).fill(email);
  await asha.getByLabel("Password", { exact: true }).fill(temporary);
  await asha.getByRole("button", { name: "Sign in" }).click();
  await asha.getByLabel("Current password").fill(temporary);
  await asha.getByLabel(/^New password/).fill("asha-own-password");
  await asha.getByLabel("Type it again").fill("asha-own-password");
  await asha.getByRole("button", { name: "Save and continue" }).click();
  await expect(asha.getByRole("heading", { name: "My leads" })).toBeVisible();
  const ashaNav = asha.getByRole("navigation", { name: "Main" }).first();
  for (const hidden of ["Analytics", "Settings", "Team", "Performance"]) await expect(ashaNav.getByRole("link", { name: hidden, exact: true })).toHaveCount(0);
  await ashaNav.getByRole("link", { name: "My performance" }).click();
  await expect(asha.getByTestId("credits")).toHaveText("0");
  const code = (await asha.getByTestId("referral-code").textContent())!.trim();
  expect(code).toMatch(/^[A-Z2-9]{6}$/);

  // A new customer starts the chat through Asha's link: the lead is hers, straight away.
  const phone = `91977${String(Date.now()).slice(-7)}`;
  await customerWrites(page, phone, "Kiran", `Hi! I'd like to know more about your products. (Ref: ${code})`);
  await ashaNav.getByRole("link", { name: /Leads/ }).click();
  await asha.getByRole("region", { name: "Leads" }).getByRole("link", { name: /Kiran/ }).click();
  const details = asha.getByRole("complementary", { name: "Lead details" });
  await expect(details.getByText(`${name} (own link)`)).toBeVisible();
  await asha.getByLabel("Your message").fill("Hi Kiran, Asha here! What are you looking for?");
  await asha.getByRole("button", { name: "Send", exact: true }).click();
  await expect(asha.getByRole("region", { name: "Conversation" }).getByText("What are you looking for?", { exact: false })).toBeVisible();
  await asha.getByLabel("Mark lead as").selectOption("converted");
  await expect(details.getByText("Credits from this lead")).toBeVisible();
  await ashaNav.getByRole("link", { name: "My performance" }).click();
  await expect(asha.getByTestId("credits")).toHaveText("27"); // fast reply 3 + sale 20 + own-lead bonus 4
  await expect(asha.getByText("Own-lead bonus: Kiran")).toBeVisible();
  await asha.screenshot({ path: `${SHOTS}/19-my-performance.png`, fullPage: true });

  // The admin gives an unassigned lead to Asha; she is told at once.
  await nav.getByRole("link", { name: /Leads/ }).click();
  const list = page.getByRole("region", { name: "Leads" });
  await list.getByRole("tab", { name: /Unassigned/ }).click();
  await list.getByRole("link").first().click();
  const adminDetails = page.getByRole("complementary", { name: "Lead details" });
  const giveTo = adminDetails.getByLabel("Give to");
  await giveTo.selectOption((await giveTo.locator("option", { hasText: name }).getAttribute("value"))!);
  await adminDetails.getByLabel("Note for the salesperson").fill("Wants delivery this week");
  await adminDetails.getByRole("button", { name: "Assign" }).click();
  await expect(adminDetails.getByText(name, { exact: true })).toBeVisible();
  await expect(adminDetails.getByRole("list", { name: "Owner history" })).toContainText("Wants delivery this week");
  await page.screenshot({ path: `${SHOTS}/20-assigned.png` });
  await ashaNav.getByRole("link", { name: /Alerts/ }).click();
  await expect(asha.getByText(/New lead for you/).first()).toBeVisible({ timeout: 10000 });

  await nav.getByRole("link", { name: "Performance" }).click();
  const row = page.getByRole("row", { name: new RegExp(name) });
  await expect(row.getByRole("cell").nth(2)).toHaveText("27");
  await page.screenshot({ path: `${SHOTS}/21-team-performance.png`, fullPage: true });
  await asha.context().close();
});

test("week 9: business name, templates, prices, alerts, lockout and catalog files", async ({ page, browser }) => {
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main" }).first();

  // Business: the name the assistant uses, shown at the top for everyone.
  await openSettings(page, "Business");
  const businessName = page.getByLabel("Business name");
  const original = await businessName.inputValue();
  await businessName.fill(`${original} Chennai`);
  await page.getByRole("button", { name: "Save business" }).click();
  await expect(nav.getByText(`${original} Chennai`)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/22-settings-business.png` });
  await businessName.fill(original);
  await page.getByRole("button", { name: "Save business" }).click();
  await expect(nav.getByText(original, { exact: true })).toBeVisible();

  // Templates: where each is used, nothing that would fail.
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("link", { name: "WhatsApp templates" }).click();
  await expect(page.getByText("Every template in use is listed with the right number of values.")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Lead form welcome" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/23-settings-templates.png`, fullPage: true });

  // Prices: saved and still there after a reload.
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("link", { name: "Message prices" }).click();
  const marketing = page.getByLabel("Marketing template (₹)");
  const rate = await marketing.inputValue();
  await marketing.fill("0.95");
  await page.getByRole("button", { name: "Save prices" }).click();
  await expect(page.getByText("Saved. Messages from now on use the new prices", { exact: false })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Marketing template (₹)")).toHaveValue("0.95");
  await page.getByLabel("Marketing template (₹)").fill(rate);
  await page.getByRole("button", { name: "Save prices" }).click();
  await expect(page.getByRole("button", { name: "Save prices" })).toBeDisabled();

  // Alerts show who got them (test mode here: written to the log, not sent).
  await nav.getByRole("link", { name: /Alerts/ }).click();
  await expect(page.getByText(/Email to .+ \(test mode, not sent\)/).first()).toBeVisible();

  // Lockout: five wrong passwords lock a new colleague out, until an admin unlocks them.
  await nav.getByRole("link", { name: "Team" }).click();
  await page.getByRole("button", { name: "Add a person" }).click();
  const stamp = String(Date.now()).slice(-6);
  const email = `dev.${stamp}@store.test`;
  await page.getByLabel("Name").fill(`Dev ${stamp}`);
  await page.getByLabel(/^Email/).fill(email);
  await page.getByLabel(/Make a temporary password/).check(); // Week 13: an invitation is the default when email works
  await page.getByRole("button", { name: "Add and make a password" }).click();
  const temporary = (await page.getByTestId("temporary-password").textContent())!.trim();
  const dev = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  await dev.goto("/login");
  await dev.getByLabel(/^Email/).fill(email);
  for (let i = 0; i < 5; i++) {
    await dev.getByLabel("Password", { exact: true }).fill(`guess-${i}`);
    await dev.getByRole("button", { name: "Sign in" }).click();
    await expect(dev.getByRole("alert")).toHaveText("Incorrect email or password");
  }
  await dev.getByLabel("Password", { exact: true }).fill(temporary);
  await dev.getByRole("button", { name: "Sign in" }).click();
  await expect(dev.getByRole("alert")).toContainText("Too many failed sign-ins. Try again in 15 minutes");
  await page.reload();
  const row = page.getByRole("row", { name: new RegExp(`Dev ${stamp}`) });
  await expect(row.getByText(/Locked until .* after 5 wrong passwords/)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/24-team-locked.png` });
  await row.getByRole("button", { name: "Unlock" }).click();
  await expect(row.getByText(/Locked until/)).toHaveCount(0);
  await dev.getByRole("button", { name: "Sign in" }).click();
  await dev.getByLabel("Current password").fill(temporary);
  await dev.getByLabel(/^New password/).fill("dev-own-password");
  await dev.getByLabel("Type it again").fill("dev-own-password");
  await dev.getByRole("button", { name: "Save and continue" }).click();
  await expect(dev.getByRole("heading", { name: "My leads" })).toBeVisible();

  // Their own alerts: Telegram too, not every kind; then a test alert.
  await dev.goto("/account");
  await dev.getByLabel("Telegram chat ID").fill("5551234");
  await dev.getByLabel("A customer writes while a person is handling them").uncheck();
  await dev.getByRole("button", { name: "Save alerts" }).click();
  await dev.getByRole("button", { name: "Send me a test" }).click();
  await expect(dev.getByText(/Telegram:/)).toContainText("written to the server log (test mode)");
  await dev.screenshot({ path: `${SHOTS}/25-your-alerts.png`, fullPage: true });
  await page.reload();
  await expect(page.getByRole("row", { name: new RegExp(`Dev ${stamp}`) })).toBeVisible();
  await openSettings(page, "Who gets alerts");
  await expect(page.getByRole("listitem").filter({ hasText: `Dev ${stamp}` })).toContainText("Email and Telegram");
  await dev.context().close();

  // Catalog: export for Excel, import it back - nothing changes.
  await nav.getByRole("link", { name: "Products" }).click();
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export", exact: true }).click()]);
  expect(file.suggestedFilename()).toMatch(/^catalog-\d{4}-\d{2}-\d{2}\.csv$/);
  const saved = `${SHOTS}/catalog.csv`;
  await file.saveAs(saved);
  await page.getByLabel("Catalog file to import").setInputFiles(saved);
  const dialog = page.getByRole("dialog", { name: "Import catalog" });
  await expect(dialog.getByText(/^0 new, 0 changed, \d+ the same/)).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Import" })).toBeDisabled();
  await page.screenshot({ path: `${SHOTS}/26-catalog-import.png` });
  await dialog.getByRole("button", { name: "Cancel" }).click();
});

test("week 10: the audit log, filtered, checked and exported", async ({ page }) => {
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main" }).first();
  await nav.getByRole("link", { name: "Audit log" }).click();
  await expect(page.getByTestId("chain-status")).toContainText(/Intact: \d+ entries checked/);
  // Earlier tests added people and gave out a lead: find them in plain words.
  await page.getByLabel("What").selectOption("team");
  const entries = page.getByRole("list", { name: "Audit entries" });
  await expect(entries.getByText(/added .+ as a salesperson/).first()).toBeVisible();
  await page.getByLabel("What").selectOption("leads");
  const given = entries.getByText(/gave .+'s lead to /).first();
  await expect(given).toBeVisible();
  await given.click();
  await entries.getByRole("button", { name: /^Everything about / }).first().click();
  await expect(page.getByText(/^About .+'s lead$/)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/27-audit-log.png`, fullPage: true });
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export CSV" }).click()]);
  expect(file.suggestedFilename()).toMatch(/^audit-log-\d{4}-\d{2}-\d{2}\.csv$/);
  // A salesperson's lead history is one click from the Team page.
  await nav.getByRole("link", { name: "Team" }).click();
  await page.getByRole("link", { name: "History" }).nth(1).click();
  await expect(page).toHaveURL(/\/audit\?target_id=/);
  await expect(page.getByRole("list", { name: "Audit entries" }).locator("li").first()).toBeVisible();
});

test("week 11: system status, customer data, and a strict content security policy", async ({ page }) => {
  const violations: string[] = [];
  await page.exposeFunction("__csp", (t: string) => violations.push(t));
  await page.addInitScript(() =>
    document.addEventListener("securitypolicyviolation", (e) =>
      (window as unknown as { __csp: (t: string) => void }).__csp(`${e.violatedDirective} ${e.blockedURI}`),
    ),
  );
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main" }).first();
  for (const name of ["Analytics", "Products", "Team", "Audit log", "Alerts"]) {
    await nav.getByRole("link", { name }).click();
    await page.waitForLoadState("networkidle");
  }
  await page.goto("/settings/system");
  const checks = page.getByRole("list", { name: "Checks" });
  await expect(checks.locator('[data-check="database"]')).toContainText("Working");
  await expect(checks.locator('[data-check="worker"]')).toContainText("Running");
  await expect(page.getByRole("list", { name: "Setup" })).toContainText("Test mode");
  await page.getByRole("button", { name: "Check the AI model" }).click();
  await expect(checks.locator('[data-check="model"]')).toContainText("Test model");
  await page.screenshot({ path: `${SHOTS}/28-system.png`, fullPage: true });
  await page.goto("/settings/customer-data");
  await expect(page.getByTestId("retention-preview")).toContainText("erases 0 customers");
  await page.getByLabel("Erase customers with no activity").selectOption("on");
  await expect(page.getByTestId("retention-preview")).toContainText("erases 0 customers");
  await page.screenshot({ path: `${SHOTS}/29-customer-data.png`, fullPage: true });
  expect(violations).toEqual([]);
});

test("week 12: installable app, notifications on this device, before and now, go-live checklist", async ({ page, context }) => {
  await context.grantPermissions(["notifications"]);
  // The test browser can't reach Google's push service, and CI's headless shell has no Push API at
  // all: stand in for both, with a real P-256 key pair so the server accepts the subscription.
  await page.addInitScript(() => {
    const b64u = (buf: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    const fake = {
      getSubscription: async () => null,
      subscribe: async () => {
        const pair = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
        const raw = await crypto.subtle.exportKey("raw", pair.publicKey);
        const auth = crypto.getRandomValues(new Uint8Array(16)).buffer;
        const json = { endpoint: "https://fcm.googleapis.com/fcm/send/e2e-test-device", keys: { p256dh: b64u(raw), auth: b64u(auth) } };
        return { endpoint: json.endpoint, toJSON: () => json };
      },
    };
    const w = window as unknown as Record<string, unknown>;
    if (!("PushManager" in w)) w.PushManager = function PushManager() {};
    Object.defineProperty(ServiceWorkerRegistration.prototype, "pushManager", { get: () => fake, configurable: true });
    if (!("Notification" in w)) w.Notification = {};
    // The headless shell answers "denied" whatever was granted.
    Object.defineProperty(w.Notification, "permission", { get: () => "granted", configurable: true });
    (w.Notification as { requestPermission: () => Promise<string> }).requestPermission = async () => "granted";
  });
  await signIn(page);
  // Installable: manifest, icons and the service worker that shows notifications.
  const manifest = await (await page.request.get("/manifest.webmanifest")).json();
  expect(manifest.display).toBe("standalone");
  expect((await page.request.get(manifest.icons[1].src)).headers()["content-type"]).toBe("image/png");
  const scope = await page.evaluate(async () => (await navigator.serviceWorker.ready).scope);
  expect(scope).toMatch(/\/$/);

  const nav = page.getByRole("navigation", { name: "Main" }).first();
  await page.goto("/account");
  await page.getByRole("button", { name: "Turn on for this device" }).click();
  await expect(page.getByRole("list", { name: "Your devices" })).toContainText(/Chrome on (Linux|Windows|Mac)/);
  await page.screenshot({ path: `${SHOTS}/30-notifications.png`, fullPage: true });

  await page.goto("/settings/before");
  await page.getByLabel("Median first reply (minutes)").fill("180");
  await page.getByLabel("Leads who reply (%)").fill("20");
  await page.getByRole("button", { name: "Save" }).click();
  await nav.getByRole("link", { name: "Analytics" }).click();
  const table = page.getByRole("table", { name: "Before and now" });
  await expect(table).toContainText("Median first response (minutes)");
  await expect(table.getByRole("row").nth(1)).toContainText("Better");
  await page.screenshot({ path: `${SHOTS}/31-before-and-now.png`, fullPage: true });

  await page.goto("/settings/go-live");
  await page.getByRole("button", { name: "Run the checks" }).click();
  await expect(page.getByTestId("golive-verdict")).toContainText("Not ready yet", { timeout: 30_000 });
  await expect(page.getByRole("list", { name: "Meta" })).toContainText("Connected to Meta - Fix this");
  await expect(page.getByRole("list", { name: "Your business" })).toContainText("Figures from before - OK");
  await page.screenshot({ path: `${SHOTS}/32-go-live.png`, fullPage: true });
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test("inbox, conversation and details work on a phone", async ({ page }) => {
    await signIn(page);
    await page.screenshot({ path: `${SHOTS}/14-phone-inbox.png` });
    await page.getByRole("link", { name: /Lakshmi R/ }).click();
    await expect(page.getByRole("region", { name: "Leads" })).toBeHidden();
    const convo = page.getByRole("region", { name: "Conversation" });
    await expect(convo.getByText("Thanks for the voice note!", { exact: false })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/15-phone-lead.png` });
    await page.getByRole("button", { name: "Details" }).click();
    await expect(page.getByRole("complementary", { name: "Lead details" })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/16-phone-details.png` });
    await page.getByRole("button", { name: "Close" }).click();
    await page.getByRole("link", { name: "Back to leads" }).click();
    await expect(page.getByRole("region", { name: "Leads" })).toBeVisible();
    const width = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(width).toBeLessThanOrEqual(390); // no sideways scrolling
    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page.getByRole("img", { name: /New leads per day/ })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/17-phone-analytics.png`, fullPage: true });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    // Week 7: the rest of the pages, the account and Sign out are under "You".
    await page.getByRole("link", { name: "You" }).click();
    await expect(page.getByRole("heading", { name: "Your account" })).toBeVisible();
    for (const name of ["Settings", "Team", "Activity"]) await expect(page.getByRole("link", { name })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/18-phone-account.png`, fullPage: true });
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page).toHaveURL(/\/login/);
  });
});

// ============================================================================ Week 13

test.describe("week 13: accounts by email", () => {
  type Mail = { to: string; subject: string; text: string };

  async function mailFor(request: import("@playwright/test").APIRequestContext, to: string): Promise<Mail> {
    for (let i = 0; i < 40; i++) {
      const r = await request.get(`/api/mailbox?to=${encodeURIComponent(to)}`);
      const mails = (await r.json()) as Mail[];
      if (mails.length) return mails[0];
      await new Promise((res) => setTimeout(res, 250));
    }
    throw new Error(`no email to ${to}`);
  }

  async function adminToken(request: import("@playwright/test").APIRequestContext): Promise<string> {
    const r = await request.post("/api/auth/login", { form: { username: EMAIL, password: PASSWORD } });
    return (await r.json()).access_token;
  }

  test.beforeEach(async ({ request }) => {
    // These read codes from the test mailbox: only on test servers without email (never production).
    test.skip((await request.get("/api/mailbox")).status() !== 200, "needs the test mailbox");
  });

  test("an invitation, from adding the person to their first sign-in", async ({ page, browser, request }) => {
    await signIn(page);
    await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Team" }).click();
    await page.getByRole("button", { name: "Add a person" }).click();
    const email = `asha.${Date.now()}@store.test`;
    await page.getByLabel("Name").fill("Asha Invited");
    await page.getByLabel(/^Email/).fill(email);
    await page.getByRole("button", { name: "Add and send invitation" }).click();
    await expect(page.getByText(`Invitation sent to ${email}`)).toBeVisible();
    await expect(page.getByRole("row", { name: /Asha Invited/ }).getByText(/Invited · link works/)).toBeVisible();

    const mail = await mailFor(request, email);
    const link = new URL(/https?:\/\/\S+\/invite#\S+/.exec(mail.text)![0]);
    const asha = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage();
    await asha.goto(link.pathname + link.hash);
    await expect(asha.getByRole("heading", { name: "Welcome, Asha" })).toBeVisible();
    await asha.getByLabel(/^Your password/).fill("asha chooses her own words");
    await asha.getByLabel("Type it again").fill("asha chooses her own words");
    await asha.getByRole("button", { name: "Set my password" }).click();
    await expect(asha).toHaveURL(/\/login/);
    await expect(asha.getByText("Your password is set. Sign in with it now.")).toBeVisible();
    await expect(asha.getByLabel(/^Email/)).toHaveValue(email);
    await asha.getByLabel("Password", { exact: true }).fill("asha chooses her own words");
    await asha.getByRole("button", { name: "Sign in" }).click();
    await expect(asha).toHaveURL(/\/leads/);
    await asha.goto(link.pathname + link.hash); // used once: the link no longer works
    await expect(asha.getByText(/expired or was already used/)).toBeVisible();
  });

  test("forgot password: a code by email, a new password, signed in", async ({ page, request }) => {
    const token = await adminToken(request);
    const email = `kiran.${Date.now()}@store.test`;
    await request.post("/api/team", { headers: { Authorization: `Bearer ${token}` }, data: { email, name: "Kiran Forgot", method: "password" } });
    await page.goto("/login");
    await page.getByLabel(/^Email/).fill(email);
    await page.getByRole("link", { name: "Forgot your password?" }).click();
    await expect(page.getByRole("heading", { name: "Forgot your password?" })).toBeVisible();
    await page.getByRole("button", { name: "Send me a code" }).click();
    await expect(page.getByText(/we've sent it a 6-digit code/)).toBeVisible();
    await page.getByRole("link", { name: "I have the code" }).click();
    const code = /(\d{3}) (\d{3})/.exec((await mailFor(request, email)).subject)!.slice(1).join(" ");
    await page.getByLabel(/Code from the email/).fill(code);
    await page.getByLabel(/^New password/).fill("kiran remembers this one");
    await page.getByLabel("Type it again").fill("kiran remembers this one");
    await page.getByRole("button", { name: "Change my password" }).click();
    await expect(page.getByText("Your password is changed. Sign in with it now.")).toBeVisible();
    await page.getByLabel("Password", { exact: true }).fill("kiran remembers this one");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/leads/); // the reset replaced the temporary password too
  });

  test("a session that ends says so and comes back to the same page", async ({ page, request }) => {
    await signIn(page);
    await page.goto("/team");
    await expect(page.getByRole("heading", { name: "Team" })).toBeVisible();
    const token = await page.evaluate(() => localStorage.getItem("leaddesk.token"));
    await request.post("/api/auth/logout", { headers: { Authorization: `Bearer ${token}` } }); // ended elsewhere
    await page.reload();
    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByText(/Your session ended/)).toBeVisible();
    await page.reload(); // still says so (Week 14: the page may notice before a reload)
    await expect(page.getByText(/Your session ended/)).toBeVisible();
    await page.getByLabel(/^Email/).fill(EMAIL);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/team$/);
  });

  test("the privacy notice is public", async ({ page }) => {
    await page.goto("/login");
    await page.getByRole("link", { name: "Privacy notice" }).click();
    await expect(page.getByRole("heading", { name: "Privacy notice" })).toBeVisible();
    await expect(page.getByText(/Data Protection Board of India/)).toBeVisible();
  });
});

test.describe("week 14: devices, your data, overview, errors, performance", () => {
  test("the overview, then your devices: another one signed out from here", async ({ page, browser }) => {
    await signIn(page);
    await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Overview" }).click();
    await expect(page.getByText("New leads today")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Team" })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/week14-overview.png`, fullPage: true });

    // The same person on a phone
    const phone = await (await browser.newContext({ viewport: { width: 390, height: 844 }, userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1" })).newPage(); // prettier-ignore
    await phone.goto("/login");
    await phone.getByLabel(/^Email/).fill(EMAIL);
    await phone.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await phone.getByRole("button", { name: "Sign in" }).click();
    await expect(phone).toHaveURL(/\/overview/);

    await page.goto("/account");
    const devices = page.getByRole("list", { name: "Signed-in devices" });
    await expect(devices.getByText("This device")).toBeVisible();
    await expect(devices.getByText("Safari on iPhone").first()).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/week14-devices.png`, fullPage: true });
    await devices.getByRole("button", { name: /Sign out: Safari on iPhone/ }).first().click();
    await expect(page.getByText("Signed out on that device.")).toBeVisible();
    await phone.reload();
    await expect(phone).toHaveURL(/\/login/);
    await expect(phone.getByText(/Your session ended/)).toBeVisible();
  });

  test("download my data", async ({ page }) => {
    await signIn(page);
    await page.goto("/account");
    const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download my data" }).click()]);
    expect(file.suggestedFilename()).toBe("lead-desk-my-data.json");
  });

  test("a dashboard error shows up grouped on Settings -> Errors", async ({ page }) => {
    await signIn(page);
    await page.evaluate(() => {
      setTimeout(() => {
        throw new Error("e2e: a deliberate dashboard error");
      });
    });
    await openSettings(page, "Errors");
    await expect(page.getByText("e2e: a deliberate dashboard error")).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: /e2e: a deliberate dashboard error/ }).click();
    await page.getByRole("button", { name: "Mark resolved" }).click();
    await expect(page.getByText(/Marked resolved/)).toBeVisible();
  });

  test("performance: response times and the slowest routes", async ({ page }) => {
    await signIn(page);
    await openSettings(page, "Performance");
    await expect(page.getByText("Median answer")).toBeVisible();
    await expect(page.getByRole("region", { name: "Route" }).getByText(/GET \/api\//).first()).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/week14-performance.png`, fullPage: true });
  });
});
