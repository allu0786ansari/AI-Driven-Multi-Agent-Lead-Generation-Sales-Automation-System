// Shared by the page tests: a signed-in person, a fetch stub that answers by "METHOD /path", and a wrapper.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";
import { ToastProvider } from "../components/toasts";
import { setToken } from "../lib/api";
import { AuthProvider, type Me, type Permission } from "../lib/auth";
import type { Member } from "./Team";

export const ALL: Permission[] = [
  "leads.view", "leads.view_all", "leads.work", "leads.assign", "leads.erase", "catalog.view", "catalog.manage",
  "templates.view", "nurture.view", "nurture.run", "settings.view", "settings.manage", "analytics.view", "costs.view",
  "performance.own", "performance.team", "system.view", "team.manage", "audit.view", "notifications", "data.export",
]; // prettier-ignore
export const SALES: Permission[] = ["leads.view", "leads.work", "catalog.view", "templates.view", "notifications", "performance.own"];

export function person(role: "admin" | "salesperson"): Me {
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
    email_verified: true,
    password_changed_at: null,
    pending_email: null,
  };
}

export const member = (over: Partial<Member>): Member => ({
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

export type Handler = (url: string, init?: RequestInit) => unknown;

export function serve(routes: Record<string, Handler | unknown>) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const raw = init?.body;
      calls.push({ url, method, body: raw instanceof FormData ? raw : raw ? JSON.parse(String(raw)) : null });
      const key = Object.keys(routes).find((k) => `${method} ${url}`.startsWith(k));
      if (!key) return new Response(JSON.stringify({ detail: `no mock for ${method} ${url}` }), { status: 404 });
      const r = routes[key];
      const body = typeof r === "function" ? (r as Handler)(url, init) : r;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  return calls;
}

export function wrap(children: ReactNode) {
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

/** Render a page at a URL, with its route pattern (for pages that read URL parameters). */
export function wrapAt(path: string, pattern: string, element: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <ToastProvider>
          <AuthProvider>
            <Routes>
              <Route path={pattern} element={element} />
            </Routes>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

export function signedIn(): void {
  beforeEach(() => setToken("t"));
  afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
  });
}
