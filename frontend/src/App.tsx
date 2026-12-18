import { Route, Routes } from "react-router-dom";

import { ProtectedRoute } from "@/auth/ProtectedRoute";
import { ApiKeyGate } from "@/components/ApiKeyGate";
import { SectionRedirect } from "@/components/SectionRedirect";
import { AdminLayout } from "@/layouts/AdminLayout";
import { UserLayout } from "@/layouts/UserLayout";
import { AdminLoginPage } from "@/pages/AdminLoginPage";
import { LandingPage } from "@/pages/LandingPage";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { OnboardingPage } from "@/pages/OnboardingPage";
import { RegisterPage } from "@/pages/RegisterPage";
import { AdminAnalyticsPage } from "@/pages/admin/AdminAnalyticsPage";
import { AdminAuditLogsPage } from "@/pages/admin/AdminAuditLogsPage";
import { AdminDashboardPage } from "@/pages/admin/AdminDashboardPage";
import { AdminModelsPricingPage } from "@/pages/admin/AdminModelsPricingPage";
import { AdminOperationsPage } from "@/pages/admin/AdminOperationsPage";
import { AdminPaymentsPage } from "@/pages/admin/AdminPaymentsPage";
import { AdminProvidersPage } from "@/pages/admin/AdminProvidersPage";
import { AdminReconciliationPage } from "@/pages/admin/AdminReconciliationPage";
import { AdminRoutingPage } from "@/pages/admin/AdminRoutingPage";
import { AdminTenantsPage } from "@/pages/admin/AdminTenantsPage";
import { AdminUsersPage } from "@/pages/admin/AdminUsersPage";
import { AdminWalletsPage } from "@/pages/admin/AdminWalletsPage";
import { AdminWebhooksPage } from "@/pages/admin/AdminWebhooksPage";
import { ApiKeysPage } from "@/pages/user/ApiKeysPage";
import { BillingPage } from "@/pages/user/BillingPage";
import { DocsPage } from "@/pages/user/DocsPage";
import { ModelsPage } from "@/pages/user/ModelsPage";
import { PlaygroundPage } from "@/pages/user/PlaygroundPage";
import { RequestDetailPage } from "@/pages/user/RequestDetailPage";
import { SettingsPage } from "@/pages/user/SettingsPage";
import { UsagePage } from "@/pages/user/UsagePage";
import { UserDashboardPage } from "@/pages/user/UserDashboardPage";
import { UserWebhooksPage } from "@/pages/user/UserWebhooksPage";

function gated(element: React.ReactNode) {
  return <ApiKeyGate>{element}</ApiKeyGate>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/pricing" element={<SectionRedirect section="pricing" />} />
      <Route path="/features" element={<SectionRedirect section="features" />} />
      <Route path="/docs" element={<SectionRedirect section="developers" />} />
      <Route path="/developers" element={<SectionRedirect section="developers" />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/admin/login" element={<AdminLoginPage />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<UserLayout />}>
          <Route path="dashboard" element={<UserDashboardPage />} />
          <Route path="onboarding" element={<OnboardingPage />} />
          <Route path="keys" element={<ApiKeysPage />} />
          <Route path="models" element={gated(<ModelsPage />)} />
          <Route path="playground" element={gated(<PlaygroundPage />)} />
          <Route path="billing" element={<BillingPage />} />
          <Route path="usage" element={<UsagePage />} />
          <Route path="requests/:requestId" element={gated(<RequestDetailPage />)} />
          <Route path="webhooks" element={<UserWebhooksPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="docs-site" element={<DocsPage />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute role="super_admin" />}>
        <Route path="admin" element={<AdminLayout />}>
          <Route index element={<AdminDashboardPage />} />
          <Route path="analytics" element={<AdminAnalyticsPage />} />
          <Route path="models" element={<AdminModelsPricingPage />} />
          <Route path="providers" element={<AdminProvidersPage />} />
          <Route path="wallets" element={<AdminWalletsPage />} />
          <Route path="payments" element={<AdminPaymentsPage />} />
          <Route path="reconciliation" element={<AdminReconciliationPage />} />
          <Route path="operations" element={<AdminOperationsPage />} />
          <Route path="webhooks" element={<AdminWebhooksPage />} />
          <Route path="users" element={<AdminUsersPage />} />
          <Route path="tenants" element={<AdminTenantsPage />} />
          <Route path="routing" element={<AdminRoutingPage />} />
          <Route path="audit" element={<AdminAuditLogsPage />} />
        </Route>
      </Route>

      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
