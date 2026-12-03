import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, getToken, login as apiLogin, setToken, setUnauthorizedHandler } from "./api";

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
  | "notifications";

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
}

interface AuthState {
  token: string | null;
  me: Me | null;
  /** Hides what the person may not use. The server checks again on every request. */
  can: (permission: Permission) => boolean;
  signIn: (email: string, password: string) => Promise<void>;
  /** After a password change: the old token no longer works, this is the new one. */
  replaceToken: (token: string) => Promise<void>;
  signOut: () => void;
  /** Reload who I am (e.g. after the business name changed). */
  refreshMe: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(() => getToken());
  const [me, setMe] = useState<Me | null>(null);
  const queryClient = useQueryClient();

  const signOut = useCallback(() => {
    setToken(null);
    setTokenState(null);
    setMe(null);
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => setUnauthorizedHandler(signOut), [signOut]);

  useEffect(() => {
    if (!token) return;
    api<Me>("/api/auth/me").then(setMe, () => undefined);
  }, [token]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const t = await apiLogin(email, password);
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
    () => ({ token, me, can, signIn, replaceToken, signOut, refreshMe }),
    [token, me, can, signIn, replaceToken, signOut, refreshMe],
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
