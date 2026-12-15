import { useAuth } from "@/auth/auth-context";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function AdminDashboardPage() {
  const { user } = useAuth();
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">Admin overview</h1>
        <Badge variant="outline">M5</Badge>
      </div>
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Signed in as {user?.email}</CardTitle>
          <CardDescription>
            Platform KPIs (revenue, requests, error rate, p95 latency, provider health) arrive with
            milestone M5. All admin screens are gated by role in the UI and enforced by the backend.
          </CardDescription>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          Available APIs today: analytics, pricing, wallets, payments, reconciliation, operations,
          alerts and provider sync. Use the sidebar to explore placeholders that map to them.
        </CardContent>
      </Card>
    </div>
  );
}
