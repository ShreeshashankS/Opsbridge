import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { ProtectedRoute, RequirePermission } from "./components/ProtectedRoute";
import { AnalyticsPage } from "./features/analytics/AnalyticsPage";
import { LoginPage } from "./features/authentication/LoginPage";
import { TicketDetailPage } from "./features/tickets/TicketDetailPage";
import { TicketListPage } from "./features/tickets/TicketListPage";
import { AuthProvider } from "./lib/auth";
import { NotFoundPage } from "./pages/NotFoundPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // An auth failure is handled by the http layer; retrying a 4xx just
      // delays the redirect to the login screen.
      retry: (failureCount, error) => {
        const status = (error as { status?: number }).status;
        if (status && status >= 400 && status < 500) {
          return false;
        }
        return failureCount < 2;
      },
      staleTime: 15_000,
      refetchOnWindowFocus: false,
    },
  },
});

export default function App(): JSX.Element {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />

            <Route element={<ProtectedRoute />}>
              <Route element={<Layout />}>
                <Route index element={<Navigate to="/tickets" replace />} />
                <Route path="/tickets" element={<TicketListPage />} />
                <Route path="/tickets/:ticketId" element={<TicketDetailPage />} />
                <Route
                  path="/analytics"
                  element={
                    <RequirePermission permission="analytics">
                      <AnalyticsPage />
                    </RequirePermission>
                  }
                />
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
