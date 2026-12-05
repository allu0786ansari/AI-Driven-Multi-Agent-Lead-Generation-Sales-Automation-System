/** Week 13: signing in and out, forgot password, invitations, email rules, privacy, error screens. */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary, NotFound } from "../components/errors";
import { clearEndedSession, safeReturnPath, takeEndedSession } from "../lib/auth";
import { emailProblem, suggestEmail } from "../lib/email";
import { AcceptInvite, ForgotPassword, ResetPassword } from "./AccountAccess";
import { Login } from "./Login";
import { Privacy } from "./Privacy";
import { serve, wrap, wrapAt } from "./testkit";

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  window.location.hash = "";
});

describe("email rules in the browser (the server's, app/domain/email.py)", () => {
  it.each([
    ["Priya@Example.com", null],
    ["ravi@दुकान.भारत", null],
    ["meena@shop", "The part after @ should look like gmail.com or shop.co.in"],
    ["me..na@shop.in", "The part before @ can have letters, digits and . _ - + (no dot at the start or end, and not two dots in a row)"],
    ["meena@192.168.1.1", "Use a domain name after the @, not an IP address"],
    ["a b@shop.in", "An email address has no spaces"],
  ])("%s", (raw, problem) => expect(emailProblem(raw)).toBe(problem));

  it("suggests the common domain for a slip", () => {
    expect(suggestEmail("meena@gmial.com")).toBe("meena@gmail.com");
    expect(suggestEmail("ravi@yaho.co.in")).toBe("ravi@yahoo.co.in");
    expect(suggestEmail("owner@sharmakitchen.in")).toBeNull();
    expect(suggestEmail("ravi@gmail.com")).toBeNull();
  });
});

describe("where sign-in returns to", () => {
  it("only paths inside the dashboard", () => {
    expect(safeReturnPath("/leads/abc?x=1")).toBe("/leads/abc?x=1");
    expect(safeReturnPath("//evil.example")).toBeNull();
    expect(safeReturnPath("https://evil.example")).toBeNull();
    expect(safeReturnPath("/\\evil.example")).toBeNull();
    expect(safeReturnPath("/login")).toBeNull();
  });

  it("says the session ended, also if the page mounts again, until the next sign-in", async () => {
    sessionStorage.setItem("lead-desk:session-ended", "/leads/abc");
    serve({});
    const first = wrap(<Login />);
    expect(await screen.findByText(/Your session ended/)).toBeInTheDocument();
    expect(sessionStorage.getItem("lead-desk:session-ended")).toBe("/leads/abc"); // a reload still says so
    first.unmount();
    wrap(<Login />); // mounted again in the same page load: still says so
    expect(await screen.findByText(/Your session ended/)).toBeInTheDocument();
    expect(takeEndedSession()).toBe("/leads/abc");
    clearEndedSession(); // what signing in does
    expect(takeEndedSession()).toBeNull();
    expect(sessionStorage.getItem("lead-desk:session-ended")).toBeNull();
    expect(screen.getByRole("link", { name: "Forgot your password?" })).toHaveAttribute("href", "/forgot-password");
    expect(screen.getByRole("button", { name: "Show password" })).toBeInTheDocument();
  });
});

describe("forgot password", () => {
  it("asks for a code and offers the next step", async () => {
    const calls = serve({ "POST /api/auth/forgot": { message: "If an account uses that email, we've sent it a 6-digit code." } });
    wrapAt("/forgot-password?email=ravi%40shop.in", "/forgot-password", <ForgotPassword />);
    await userEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    expect(await screen.findByText(/we've sent it a 6-digit code/)).toBeInTheDocument();
    expect(calls[0].body).toEqual({ email: "ravi@shop.in" });
    expect(screen.getByRole("link", { name: "I have the code" })).toHaveAttribute("href", "/reset-password?email=ravi%40shop.in");
  });

  it("resets with the code as printed in the email, once the new password passes the rules", async () => {
    const calls = serve({
      "POST /api/auth/password-check": { ok: true, problems: [], min_length: 15, max_length: 128 },
      "POST /api/auth/reset": { message: "Your password is changed. Sign in with it now." },
    });
    wrapAt("/reset-password?email=ravi%40shop.in", "/reset-password", <ResetPassword />);
    await userEvent.type(screen.getByLabelText(/Code from the email/), "482 913");
    const submit = screen.getByRole("button", { name: "Change my password" });
    await userEvent.type(screen.getByLabelText(/^New password/), "short");
    expect(await screen.findByText("5 of 15 characters")).toBeInTheDocument();
    expect(submit).toBeDisabled();
    await userEvent.clear(screen.getByLabelText(/^New password/));
    await userEvent.type(screen.getByLabelText(/^New password/), "mango lassi on a sunday");
    await userEvent.type(screen.getByLabelText(/Type it again/), "mango lassi on a sunday");
    await waitFor(() => expect(submit).toBeEnabled(), { timeout: 3000 });
    await userEvent.click(submit);
    await waitFor(() => expect(calls.find((c) => c.url === "/api/auth/reset")?.body).toEqual({
      email: "ravi@shop.in", code: "482913", new_password: "mango lassi on a sunday",
    })); // prettier-ignore
  });

  it("the two password boxes must match", async () => {
    serve({ "POST /api/auth/password-check": { ok: true, problems: [], min_length: 15, max_length: 128 } });
    wrapAt("/reset-password", "/reset-password", <ResetPassword />);
    await userEvent.type(screen.getByLabelText(/^New password/), "mango lassi on a sunday");
    await userEvent.type(screen.getByLabelText(/Type it again/), "mango lassi on a monday");
    expect(await screen.findByText("The two passwords are not the same")).toBeInTheDocument();
  });

  it("shows the server's reason for a password it refuses", async () => {
    serve({ "POST /api/auth/password-check": { ok: false, problems: ["Choose a password that is not your email, your name or the business name."] } });
    wrapAt("/reset-password", "/reset-password", <ResetPassword />);
    await userEvent.type(screen.getByLabelText(/^New password/), "sharma kitchen store");
    expect(await screen.findByText(/not your email, your name or the business name/, {}, { timeout: 3000 })).toBeInTheDocument();
  });
});

describe("invitations", () => {
  it("reads the link from the fragment and welcomes the person", async () => {
    window.location.hash = "#" + "t".repeat(43);
    const calls = serve({
      "POST /api/auth/invite/check": { email: "priya@shop.in", name: "Priya Nair", business_name: "Sharma Kitchen", expires_at: "2026-12-08T10:00:00Z" },
    });
    wrap(<AcceptInvite />);
    expect(await screen.findByText("Welcome, Priya")).toBeInTheDocument();
    expect(screen.getByText("Sharma Kitchen")).toBeInTheDocument();
    expect(calls[0].body).toEqual({ token: "t".repeat(43) }); // in the body, never in a URL
  });

  it("explains a used or expired link", async () => {
    window.location.hash = "#" + "t".repeat(43);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "This invitation link has expired or was already used." }), { status: 410 })));
    wrap(<AcceptInvite />);
    expect(await screen.findByText(/expired or was already used/)).toBeInTheDocument();
  });
});

describe("privacy and error screens", () => {
  beforeEach(() => undefined);

  it("renders the privacy notice from the server", async () => {
    serve({
      "GET /api/privacy": {
        business_name: "Sharma Kitchen", updated_on: "2026-12-04", ready: true,
        sections: [{ title: "Your choices and rights", paragraphs: [], bullets: ['Stop reminders at any time: reply "STOP".'] }],
      },
    }); // prettier-ignore
    wrap(<Privacy />);
    expect(await screen.findByRole("heading", { name: "Privacy notice" })).toBeInTheDocument();
    expect(screen.getByText(/reply "STOP"/)).toBeInTheDocument();
  });

  it("a crash shows a reload screen instead of a blank page", () => {
    const Boom = () => {
      throw new Error("broken");
    };
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong on this screen");
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("an unknown page says so", () => {
    serve({});
    wrap(<NotFound />);
    expect(screen.getByRole("heading", { name: "This page doesn't exist" })).toBeInTheDocument();
  });
});
