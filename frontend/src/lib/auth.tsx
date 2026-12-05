import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, getToken, login as apiLogin, setToken, setUnauthorizedHandler } from "./api";
import { applyTheme, type Theme } from "./theme";

/** What the server lets each role do (backend app/domain/roles.py). */
export type Permission =
  | "leads.view"
  | "leads.view_all"
  | "leads.work"
  | "leads.assign"
  | "leads.erase"
  | "catalog.view"
  | "catalog.manage"
  | "templates.view"
  | "nurture.view"
  | "nurture.run"
  | "settings.view"
  | "settings.manage"
  | "analytics.view"
  | "costs.view"
  | "performance.own"
  | "performance.team"
  | "system.view"
  | "team.manage"
  | "audit.view"
  | "notifications"
  | "data.export";

export interface Me {
  user_id: string;
  business_id: string;
  email: string;
  name: string;
  role: "admin" | "salesperson";
  role_label: string;
  permissions: Permission[];
  must_change_password: boolean;
  business_name: string;
  product_category: string;
  last_login_at: string | null;
  // Week 14: profile (D-076)
  phone?: string | null;
  job_title?: string | null;
  theme?: Theme;
  created_at?: string | null;
  // Week 13
  email_verified: boolean;
  password_changed_at: string | null;
  pending_email: string | null;
}

interface AuthState {
  token: string | null;
  me: Me | null;
  /** Hides what the person may not use. The server checks again on every request. */
  can: (permission: Permission) => boolean;
  signIn: (email: string, password: string) => Promise<void>;
  /** After a password change: the old token no longer works, this is the new one. */
  replaceToken: (token: string) => Promise<void>;
  /** Signs out here: the server stops accepting this token at once (Week 11). */
  signOut: () => void;
  /** Signs out on every phone and computer (e.g. a lost phone). */
  signOutEverywhere: () => Promise<void>;
  /** Reload who I am (e.g. after the business name changed). */
  refreshMe: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(() => getToken());
  const [me, setMe] = useState<Me | null>(null);
  const queryClient = useQueryClient();

  // Forget the token here only: used when the server already refused it (401).
  const forget = useCallback(() => {
    setToken(null);
    setTokenState(null);
    setMe(null);
    queryClient.clear();
  }, [queryClient]);

  // Week 13: the server refused the token (expired after 12 hours, signed out elsewhere, password
  // changed): say so on the sign-in page and come back to this page afterwards.
  useEffect(
    () =>
      setUnauthorizedHandler(() => {
        rememberSessionEnded(window.location.pathname + window.location.search);
        forget();
      }),
    [forget],
  );

  // Plain fetch, not api(): a refusal must not call the 401 handler again.
  const tell = useCallback((path: string) => {
    const t = getToken();
    return t ? fetch(path, { method: "POST", headers: { Authorization: `Bearer ${t}` } }).catch(() => undefined) : Promise.resolve(undefined);
  }, []);

  const signOut = useCallback(() => {
    void tell("/api/auth/logout");
    forget();
  }, [tell, forget]);

  const signOutEverywhere = useCallback(async () => {
    await tell("/api/auth/logout-everywhere");
    forget();
  }, [tell, forget]);

  useEffect(() => {
    if (!token) return;
    api<Me>("/api/auth/me").then(setMe, () => undefined);
  }, [token]);

  // Week 14: the person's theme, on every device they sign in on.
  useEffect(() => {
    if (me?.theme) applyTheme(me.theme);
  }, [me?.theme]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const t = await apiLogin(email, password);
      clearEndedSession();
      queryClient.clear(); // never show the previous person's data
      setMe(null);
      setToken(t);
      setTokenState(t);
    },
    [queryClient],
  );

  const replaceToken = useCallback(async (t: string) => {
    setToken(t);
    setMe(await api<Me>("/api/auth/me"));
    setTokenState(t);
  }, []);

  const refreshMe = useCallback(async () => {
    setMe(await api<Me>("/api/auth/me"));
  }, []);

  const can = useCallback((p: Permission) => me?.permissions.includes(p) ?? false, [me]);

  const value = useMemo(
    () => ({ token, me, can, signIn, replaceToken, signOut, signOutEverywhere, refreshMe }),
    [token, me, can, signIn, replaceToken, signOut, signOutEverywhere, refreshMe],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

/** Shows its children only to people with the permission. */
export function Can({ permission, children, otherwise = null }: { permission: Permission; children: ReactNode; otherwise?: ReactNode }) {
  return <>{useAuth().can(permission) ? children : otherwise}</>;
}

const ENDED = "lead-desk:session-ended";
// Pages a signed-out person is on: a late 401 arriving there must not replace the page they were on.
const SIGNED_OUT_PAGES = ["/login", "/forgot-password", "/reset-password", "/invite", "/privacy", "/mailbox"];
// Taken from storage once, kept for this page load: the sign-in page may mount more than once.
let endedPath: string | null = null;

function rememberSessionEnded(path: string): void {
  if (SIGNED_OUT_PAGES.some((p) => path === p || path.startsWith(`${p}?`) || path.startsWith(`${p}/`))) return;
  try {
    sessionStorage.setItem(ENDED, path);
  } catch {
    /* private mode: the message is a nicety */
  }
}

/** The page the person was on when their session ended (null if it didn't end that way).
 *  Kept until the next sign-in, also across a reload of the sign-in page (Week 14: the page can
 *  notice the ended session itself just before it is reloaded). */
export function takeEndedSession(): string | null {
  try {
    const path = sessionStorage.getItem(ENDED);
    if (path !== null) endedPath = path;
  } catch {
    /* private mode */
  }
  return endedPath;
}

/** Signing in: the next sign-in page starts without the note. */
export function clearEndedSession(): void {
  endedPath = null;
  try {
    sessionStorage.removeItem(ENDED);
  } catch {
    /* private mode */
  }
}

/** Only paths inside the dashboard ("/leads/x"), never "//evil.com" or a full URL. */
export function safeReturnPath(path: string | null | undefined): string | null {
  if (!path || !path.startsWith("/") || path.startsWith("//") || path.startsWith("/\\")) return null;
  if (["/login", "/forgot-password", "/reset-password", "/invite"].some((p) => path.startsWith(p))) return null;
  return path;
}
