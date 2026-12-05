import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useCallback, type ReactNode } from "react";
import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { ErrorBoundary, NotFound, OfflineBanner, StagingBanner } from "./components/errors";
import { Shell } from "./components/shell";
import { Spinner } from "./components/ui";
import { ToastProvider, useToast } from "./components/toasts";
import { ApiError } from "./lib/api";
import { AuthProvider, useAuth, type Permission } from "./lib/auth";
import { useLiveUpdates } from "./lib/live";
import { Account, ChoosePassword } from "./pages/Account";
import { Activity } from "./pages/Activity";
import { Audit } from "./pages/Audit";
import { Alerts } from "./pages/Alerts";
import { Analytics } from "./pages/Analytics";
import { Inbox, NoLeadSelected } from "./pages/Inbox";
import { LeadPane } from "./pages/lead/LeadPane";
import {
  AcceptInvite,
  ForgotPassword,
  ResetPassword,
} from "./pages/AccountAccess";
import { Login } from "./pages/Login";
import { Mailbox } from "./pages/Mailbox";
import { Privacy } from "./pages/Privacy";
import { Overview } from "./pages/Overview";
import { Products } from "./pages/Products";
import { Performance, TeamPerformance } from "./pages/Performance";
import { Settings } from "./pages/Settings";
import { Team } from "./pages/Team";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5000,
      retry: (count, err) =>
        !(err instanceof ApiError && [401, 403, 404].includes(err.status)) &&
        count < 2,
    },
  },
});

/** A page only some roles may open: others are sent to their leads (the server refuses them anyway). */
function Guard({
  permission,
  children,
}: {
  permission: Permission;
  children: ReactNode;
}) {
  return useAuth().can(permission) ? (
    <>{children}</>
  ) : (
    <Navigate to="/leads" replace />
  );
}

/** Week 14: admins start on the Overview, salespeople on their leads. */
function Home() {
  return <Navigate to={useAuth().can("analytics.view") ? "/overview" : "/leads"} replace />;
}

function SignedIn() {
  const { token, me } = useAuth();
  const location = useLocation();
  const toast = useToast();
  const onNotification = useCallback(
    (n: { title: string; lead_id: string | null; kind: string }) =>
      toast.show(n.title.replace(/^\S+\s/, ""), {
        tone: n.kind === "hot_lead" ? "hot" : "info",
        to: n.lead_id ? `/leads/${n.lead_id}` : undefined,
      }),
    [toast],
  );
  const live = useLiveUpdates({ token, onNotification });
  if (!token)
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname + location.search }}
      />
    );
  if (!me) return <Spinner label="Signing in" />;
  if (me.must_change_password) return <ChoosePassword />;
  return <Shell live={live} />;
}

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <StagingBanner />
          <OfflineBanner />
          <ToastProvider>
            <AuthProvider>
              <Routes>
                <Route path="/login" element={<Login />} />
                {/* Week 13: open without signing in */}
                <Route path="/forgot-password" element={<ForgotPassword />} />
                <Route path="/reset-password" element={<ResetPassword />} />
                <Route path="/invite" element={<AcceptInvite />} />
                <Route path="/privacy" element={<Privacy />} />
                <Route path="/mailbox" element={<Mailbox />} />
                <Route element={<SignedIn />}>
                  <Route path="/" element={<Home />} />
                  <Route
                    path="/overview"
                    element={
                      <Guard permission="analytics.view">
                        <Overview />
                      </Guard>
                    }
                  />
                  <Route path="/leads" element={<Inbox />}>
                    <Route index element={<NoLeadSelected />} />
                    <Route path=":leadId" element={<LeadPane />} />
                  </Route>
                  <Route path="/alerts" element={<Alerts />} />
                  <Route
                    path="/analytics"
                    element={
                      <Guard permission="analytics.view">
                        <Analytics />
                      </Guard>
                    }
                  />
                  <Route path="/products" element={<Products />} />
                  <Route
                    path="/settings/:section?"
                    element={
                      <Guard permission="settings.view">
                        <Settings />
                      </Guard>
                    }
                  />
                  <Route path="/account" element={<Account />} />
                  <Route
                    path="/me"
                    element={
                      <Guard permission="performance.own">
                        <Performance />
                      </Guard>
                    }
                  />
                  <Route
                    path="/performance"
                    element={
                      <Guard permission="performance.team">
                        <TeamPerformance />
                      </Guard>
                    }
                  />
                  <Route
                    path="/performance/:userId"
                    element={
                      <Guard permission="performance.team">
                        <Performance />
                      </Guard>
                    }
                  />
                  <Route
                    path="/team"
                    element={
                      <Guard permission="team.manage">
                        <Team />
                      </Guard>
                    }
                  />
                  <Route
                    path="/activity"
                    element={
                      <Guard permission="system.view">
                        <Activity />
                      </Guard>
                    }
                  />
                  <Route
                    path="/audit"
                    element={
                      <Guard permission="audit.view">
                        <Audit />
                      </Guard>
                    }
                  />
                  <Route path="*" element={<NotFound />} />
                </Route>
              </Routes>
            </AuthProvider>
          </ToastProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
