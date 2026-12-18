import {
  BarChart3,
  BookOpen,
  Boxes,
  KeyRound,
  LayoutDashboard,
  Settings,
  TerminalSquare,
  Wallet,
  Webhook,
} from "lucide-react";
import { SafeOutlet } from "@/components/RouteErrorBoundary";

import { SidebarShell, type NavItem } from "@/layouts/SidebarShell";

const items: NavItem[] = [
  { label: "Dashboard", to: "/dashboard", icon: LayoutDashboard, end: true },
  { label: "API Keys", to: "/keys", icon: KeyRound },
  { label: "Models", to: "/models", icon: Boxes },
  { label: "Playground", to: "/playground", icon: TerminalSquare },
  { label: "Billing", to: "/billing", icon: Wallet },
  { label: "Usage", to: "/usage", icon: BarChart3 },
  { label: "Webhooks", to: "/webhooks", icon: Webhook },
  { label: "Docs", to: "/docs-site", icon: BookOpen },
  { label: "Settings", to: "/settings", icon: Settings },
];

export function UserLayout() {
  return (
    <SidebarShell title="Gateway" items={items}>
      <SafeOutlet />
    </SidebarShell>
  );
}
