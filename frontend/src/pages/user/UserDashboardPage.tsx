import { AlertCircle, RefreshCw, Wallet } from "lucide-react";

import { useAuth } from "@/auth/auth-context";
import { useWallet } from "@/hooks/use-wallet";
import { formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export function UserDashboardPage() {
  const { user } = useAuth();
  const wallet = useWallet();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
        <p className="text-sm text-muted-foreground">
          Welcome back{user?.fullName ? `, ${user.fullName}` : ""}.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-2">
              <Wallet className="h-4 w-4" aria-hidden /> Wallet balance
            </CardDescription>
            {wallet.isPending ? (
              <Skeleton className="h-8 w-32" />
            ) : wallet.isError || !wallet.data ? (
              <div className="flex items-center gap-2 text-sm text-destructive">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load balance
              </div>
            ) : (
              <CardTitle className="text-3xl tabular-nums">
                {formatMoney(wallet.data.balance, wallet.data.currency)}
              </CardTitle>
            )}
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {wallet.data ? (
              <span>
                Available {formatMoney(wallet.data.available_balance, wallet.data.currency)} ·
                Reserved {formatMoney(wallet.data.reserved_balance, wallet.data.currency)}
              </span>
            ) : wallet.isError ? (
              <Button variant="outline" size="sm" onClick={() => wallet.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            ) : (
              <Skeleton className="h-4 w-48" />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Account</CardDescription>
            <CardTitle className="text-base">{user?.email}</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center gap-2 text-xs text-muted-foreground">
            <Badge variant={user?.role === "SUPER_ADMIN" ? "default" : "secondary"}>
              {user?.role === "SUPER_ADMIN" ? "Super admin" : "Developer"}
            </Badge>
            <span className="truncate">{user?.tenantName}</span>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Activity</CardDescription>
            <CardTitle className="text-base">Usage analytics</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            Requests, spend and the 7-day usage chart arrive with milestone M2.
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
