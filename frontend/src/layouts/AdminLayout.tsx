import {
  Activity,
  BarChart3,
  Boxes,
  Building2,
  CreditCard,
  GitPullRequest,
  LayoutDashboard,
  Route,
  ScrollText,
  Server,
  Users,
  Wallet,
  Webhook,
} from "lucide-react";
import { SafeOutlet } from "@/components/RouteErrorBoundary";

import { SidebarShell, type NavItem } from "@/layouts/SidebarShell";

const items: NavItem[] = [
  { label: "Overview", to: "/admin", icon: LayoutDashboard, end: true },
  { label: "Analytics", to: "/admin/analytics", icon: BarChart3 },
  { label: "Models & Pricing", to: "/admin/models", icon: Boxes },
  { label: "Providers", to: "/admin/providers", icon: Server },
  { label: "Wallets", to: "/admin/wallets", icon: Wallet },
  { label: "Payments", to: "/admin/payments", icon: CreditCard },
  { label: "Reconciliation", to: "/admin/reconciliation", icon: GitPullRequest },
  { label: "Operations", to: "/admin/operations", icon: Activity },
  { label: "Webhooks", to: "/admin/webhooks", icon: Webhook },
  { label: "Users", to: "/admin/users", icon: Users },
  { label: "Tenants", to: "/admin/tenants", icon: Building2 },
  { label: "Routing", to: "/admin/routing", icon: Route },
  { label: "Audit Logs", to: "/admin/audit", icon: ScrollText },
];

export function AdminLayout() {
  return (
    <SidebarShell title="Admin" items={items}>
      <SafeOutlet />
    </SidebarShell>
  );
}
