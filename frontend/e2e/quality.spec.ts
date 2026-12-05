/**
 * Week 13 quality audits, on every page (signed in and signed out):
 *  - screen sizes: from a 320 px phone to a 1920 px monitor, nothing makes the page scroll sideways
 *    and nothing sticks out of the screen (wide tables scroll inside their own box);
 *  - accessibility: axe-core's WCAG 2.0/2.1/2.2 A and AA rules, at phone and desktop size.
 * Runs against a server with the demo loaded (npm run e2e runs it with dashboard.spec.ts).
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const EMAIL = process.env.E2E_EMAIL ?? "owner@store.test";
const PASSWORD = process.env.E2E_PASSWORD ?? "sandbox-pass-123";

export const SIZES = [
  { name: "small phone", width: 320, height: 640 },
  { name: "phone", width: 375, height: 667 },
  { name: "large phone", width: 414, height: 896 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "tablet landscape", width: 1024, height: 768 },
  { name: "laptop", width: 1280, height: 800 },
  { name: "desktop", width: 1440, height: 900 },
  { name: "large monitor", width: 1920, height: 1080 },
];

const SETTINGS = [
  "business", "scoring", "leads", "follow-ups", "replies", "templates", "prices", "alerts", "links",
  "customer-data", "privacy", "before", "go-live", "system", "errors", "performance", "export",
]; // prettier-ignore

let token = "";
let leadId = "";
let userId = "";

test.beforeAll(async ({ request }) => {
  const r = await request.post("/api/auth/login", { form: { username: EMAIL, password: PASSWORD } });
  expect(r.ok()).toBeTruthy();
  token = (await r.json()).access_token;
  const headers = { Authorization: `Bearer ${token}` };
  const leads = await (await request.get("/api/leads?limit=1", { headers })).json();
  leadId = leads[0]?.lead_id ?? "";
  const team = await (await request.get("/api/team", { headers })).json();
  userId = team.find((m: { role: string }) => m.role === "salesperson")?.user_id ?? team[0].user_id;
});

function signedInPages(): string[] {
  return [
    "/overview", "/leads", ...(leadId ? [`/leads/${leadId}`] : []), "/alerts", "/analytics", "/performance",
    `/performance/${userId}`, "/products", "/team", "/audit", "/activity", "/account",
    ...SETTINGS.map((s) => `/settings/${s}`), "/no-such-page",
  ]; // prettier-ignore
}
const PUBLIC = ["/login", "/forgot-password", "/reset-password?email=ravi%40store.test", "/invite#not-a-real-invitation-token-123", "/privacy", "/mailbox"];

async function open(page: Page, path: string, signedIn: boolean): Promise<void> {
  await page.goto(path);
  // Present, not necessarily visible: on a phone an open lead covers the list and its heading.
  if (signedIn) await page.getByRole("navigation", { name: "Main" }).first().waitFor({ state: "attached", timeout: 15_000 });
  await page.locator("h1").first().waitFor({ state: "attached", timeout: 15_000 });
  await page.waitForTimeout(250); // charts and lists settle
}

/** Wider than the screen: the page scrolls sideways, or something sticks out (outside a scroll box). */
async function overflow(page: Page) {
  return page.evaluate(() => {
    const width = document.documentElement.clientWidth;
    const clipped = (el: Element) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const o = getComputedStyle(p).overflowX;
        if (o === "auto" || o === "scroll" || o === "hidden" || o === "clip") return true;
      }
      return false;
    };
    const offenders = [...document.querySelectorAll("body *")]
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && r.right > width + 1 && getComputedStyle(el).position !== "fixed" && !clipped(el);
      })
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""} "${(el.textContent ?? "").trim().slice(0, 40)}"`);
    return { sideways: document.documentElement.scrollWidth - width, offenders };
  });
}

test.describe("week 13: every page fits every screen size", () => {
  test("signed in, as an admin", async ({ page }) => {
    test.setTimeout(240_000);
    await page.addInitScript((t) => localStorage.setItem("leaddesk.token", t), token);
    const problems: string[] = [];
    for (const size of SIZES) {
      await page.setViewportSize(size);
      for (const path of signedInPages()) {
        await open(page, path, true);
        const o = await overflow(page);
        if (o.sideways > 0 || o.offenders.length) problems.push(`${size.width}px ${path}: +${o.sideways}px ${o.offenders.join(", ")}`);
      }
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("signed out", async ({ page }) => {
    const problems: string[] = [];
    for (const size of SIZES) {
      await page.setViewportSize(size);
      for (const path of PUBLIC) {
        await open(page, path, false);
        const o = await overflow(page);
        if (o.sideways > 0 || o.offenders.length) problems.push(`${size.width}px ${path}: +${o.sideways}px ${o.offenders.join(", ")}`);
      }
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });
});

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function axe(page: Page): Promise<string[]> {
  const result = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  return result.violations.map(
    (v) => `${v.id} (${v.impact}): ${v.help} - ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`,
  );
}

test.describe("week 13: accessibility (WCAG 2.2 AA, axe-core)", () => {
  for (const size of [SIZES[1], SIZES[6]]) {
    test(`every page at ${size.name} size`, async ({ page }) => {
      test.setTimeout(240_000);
      await page.setViewportSize(size);
      const problems: string[] = [];
      for (const path of PUBLIC) {
        await open(page, path, false);
        for (const v of await axe(page)) problems.push(`${path}: ${v}`);
      }
      await page.addInitScript((t) => localStorage.setItem("leaddesk.token", t), token);
      for (const path of signedInPages()) {
        await open(page, path, true);
        for (const v of await axe(page)) problems.push(`${path}: ${v}`);
      }
      expect(problems, problems.join("\n")).toEqual([]);
    });
  }
});
