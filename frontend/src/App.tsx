import { Route, Routes } from "react-router-dom";

import { ProtectedRoute } from "@/auth/ProtectedRoute";
import { ApiKeyGate } from "@/components/ApiKeyGate";
import { AdminLayout } from "@/layouts/AdminLayout";
import { UserLayout } from "@/layouts/UserLayout";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { PlaceholderPage } from "@/pages/PlaceholderPage";
import { AdminDashboardPage } from "@/pages/admin/AdminDashboardPage";
import { AdminAnalyticsPage } from "@/pages/admin/AdminAnalyticsPage";
import { AdminModelsPricingPage } from "@/pages/admin/AdminModelsPricingPage";
import { AdminOperationsPage } from "@/pages/admin/AdminOperationsPage";
import { AdminPaymentsPage } from "@/pages/admin/AdminPaymentsPage";
import { AdminProvidersPage } from "@/pages/admin/AdminProvidersPage";
import { AdminReconciliationPage } from "@/pages/admin/AdminReconciliationPage";
import { AdminWalletsPage } from "@/pages/admin/AdminWalletsPage";
import { ApiKeysPage } from "@/pages/user/ApiKeysPage";
import { BillingPage } from "@/pages/user/BillingPage";
import { ModelsPage } from "@/pages/user/ModelsPage";
import { PlaygroundPage } from "@/pages/user/PlaygroundPage";
import { RequestDetailPage } from "@/pages/user/RequestDetailPage";
import { UsagePage } from "@/pages/user/UsagePage";
import { UserDashboardPage } from "@/pages/user/UserDashboardPage";

function gated(element: React.ReactNode) {
  return <ApiKeyGate>{element}</ApiKeyGate>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<UserLayout />}>
          <Route index element={gated(<UserDashboardPage />)} />
          <Route path="keys" element={<ApiKeysPage />} />
          <Route path="models" element={gated(<ModelsPage />)} />
          <Route path="playground" element={gated(<PlaygroundPage />)} />
          <Route path="billing" element={gated(<BillingPage />)} />
          <Route path="usage" element={gated(<UsagePage />)} />
          <Route path="requests/:requestId" element={gated(<RequestDetailPage />)} />
          <Route path="webhooks" element={<PlaceholderPage title="Webhooks" milestone="M5" />} />
          <Route path="settings" element={<PlaceholderPage title="Settings" milestone="M5" />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute role="SUPER_ADMIN" />}>
        <Route path="admin" element={<AdminLayout />}>
          <Route index element={<AdminDashboardPage />} />
          <Route path="analytics" element={<AdminAnalyticsPage />} />
          <Route path="models" element={<AdminModelsPricingPage />} />
          <Route path="providers" element={<AdminProvidersPage />} />
          <Route path="wallets" element={<AdminWalletsPage />} />
          <Route path="payments" element={<AdminPaymentsPage />} />
          <Route path="reconciliation" element={<AdminReconciliationPage />} />
          <Route path="operations" element={<AdminOperationsPage />} />
          <Route path="webhooks" element={<PlaceholderPage title="Webhooks" milestone="M5" />} />
          <Route
            path="users"
            element={<PlaceholderPage title="Users" milestone="M5" requiresApi description="There is no admin users API yet (see docs/frontend-api-contract.md §6)." />}
          />
          <Route
            path="tenants"
            element={<PlaceholderPage title="Tenants" milestone="M5" requiresApi description="There is no admin tenants API yet (see docs/frontend-api-contract.md §6)." />}
          />
          <Route
            path="routing"
            element={<PlaceholderPage title="Routing Rules" milestone="M5" requiresApi description="Routing rules are database-administered; there is no admin API yet." />}
          />
          <Route
            path="audit"
            element={<PlaceholderPage title="Audit Logs" milestone="M5" requiresApi description="There is no audit-log API yet; reconciliation actions are visible in request metadata." />}
          />
        </Route>
      </Route>

      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
