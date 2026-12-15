import { Activity, AlertTriangle, BadgeCheck, Gauge, IndianRupee, Server, Wallet } from "lucide-react";

import { useAuth } from "@/auth/auth-context";
import {
  useAnalyticsLatency,
  useAnalyticsOverview,
  useOperationsOverview,
  usePricingReadiness,
} from "@/hooks/admin";
import { useProviderBalance } from "@/hooks/admin-management";
import { formatCount, formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { KpiCard } from "@/components/KpiCard";
import { Skeleton } from "@/components/ui/skeleton";

function pct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${(value * 100).toFixed(1)}%`;
}

function Charges({ rows }: { rows: Array<{ currency: string; total: string }> | undefined }) {
  if (!rows || rows.length === 0) return <span className="text-2xl tabular-nums">₹0.00</span>;
  return (
    <div className="flex flex-wrap gap-x-3 text-2xl font-semibold tabular-nums">
      {rows.map((row) => (
        <span key={row.currency}>{formatMoney(row.total, row.currency)}</span>
      ))}
    </div>
  );
}

export function AdminDashboardPage() {
  const { user } = useAuth();
  const overview = useAnalyticsOverview();
  const latency = useAnalyticsLatency();
  const operations = useOperationsOverview();
  const pricing = usePricingReadiness();
  const providerBalance = useProviderBalance();

  const breakers = Object.entries(operations.data?.circuit_breakers ?? {}) as Array<
    [string, { state?: string; failures?: number }]
  >;
  const p95 = (latency.data?.p95_ms as number | undefined) ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Admin overview</h1>
          <p className="text-sm text-muted-foreground">Platform health at a glance, {user?.email}.</p>
        </div>
        {operations.data && (
          <Badge variant={operations.data.reconciliation_required_count > 0 ? "warning" : "success"}>
            {operations.data.reconciliation_required_count} need reconciliation
          </Badge>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard title="Requests" icon={Activity} hint="All time in scope of the analytics window">
          {overview.isPending ? <Skeleton className="h-7 w-20" /> : <span className="text-2xl font-semibold tabular-nums">{formatCount(overview.data?.total_requests)}</span>}
        </KpiCard>
        <KpiCard title="Success rate" icon={BadgeCheck} hint={`${formatCount(overview.data?.failed_requests)} failed`}>
          {overview.isPending ? <Skeleton className="h-7 w-20" /> : <span className="text-2xl font-semibold tabular-nums">{pct(overview.data?.success_rate)}</span>}
        </KpiCard>
        <KpiCard title="p95 latency" icon={Gauge}>
          {latency.isPending ? <Skeleton className="h-7 w-20" /> : <span className="text-2xl font-semibold tabular-nums">{p95 === null ? "—" : `${Math.round(p95)} ms`}</span>}
        </KpiCard>
        <KpiCard title="Developer charges" icon={IndianRupee}>
          {overview.isPending ? <Skeleton className="h-7 w-28" /> : <Charges rows={overview.data?.developer_charges_by_currency} />}
        </KpiCard>
      </div>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="flex flex-wrap items-center gap-2 text-base">
            <Wallet className="h-4 w-4" aria-hidden /> Upstream provider balance
            {providerBalance.data?.estimated ? (
              <Badge variant="warning">estimated</Badge>
            ) : (
              <Badge variant="success">live</Badge>
            )}
            {providerBalance.data?.low_balance && <Badge variant="destructive">low balance</Badge>}
          </CardTitle>
          <CardDescription>
            Top Billing credits, provider cost vs user revenue and margin.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {providerBalance.isPending ? (
            <Skeleton className="h-16 w-full" />
          ) : providerBalance.isError || !providerBalance.data ? (
            <p className="text-sm text-destructive">Could not load the provider balance.</p>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <div>
                  <p className="text-xs text-muted-foreground">Credit balance</p>
                  <p className="text-xl font-semibold tabular-nums">
                    {formatMoney(providerBalance.data.balance, providerBalance.data.currency)}
                  </p>
                  {providerBalance.data.reserved && (
                    <p className="text-xs text-muted-foreground">
                      reserved {formatMoney(providerBalance.data.reserved, providerBalance.data.currency)}
                    </p>
                  )}
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Provider cost</p>
                  <p className="text-xl font-semibold tabular-nums">
                    {formatMoney(providerBalance.data.provider_cost, providerBalance.data.currency)}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">User revenue</p>
                  <p className="text-xl font-semibold tabular-nums">
                    {formatMoney(providerBalance.data.user_revenue, providerBalance.data.currency)}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Margin</p>
                  <p className="text-xl font-semibold tabular-nums">
                    {formatMoney(providerBalance.data.margin, providerBalance.data.currency)}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Alert threshold</p>
                  <p className="text-xl font-semibold tabular-nums">
                    {formatMoney(providerBalance.data.low_balance_threshold, providerBalance.data.currency)}
                  </p>
                </div>
              </div>
              {providerBalance.data.estimated && (
                <p className="text-xs text-muted-foreground">
                  Estimated: starting credit {formatMoney(providerBalance.data.starting_credit, providerBalance.data.currency)} minus provider cost (the Top Billing usage API was unreachable).
                </p>
              )}
              {providerBalance.data.low_balance && (
                <p
                  className="rounded-md border border-destructive/40 bg-destructive/10 p-2 text-xs text-destructive"
                  role="alert"
                >
                  Upstream balance is below{" "}
                  {formatMoney(providerBalance.data.low_balance_threshold, providerBalance.data.currency)}. Top up
                  your Top Billing credits.
                </p>
              )}
            </>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Server className="h-4 w-4" aria-hidden /> Provider health (circuit breakers)
            </CardTitle>
            <CardDescription>Open circuits stop routing to that provider until recovery.</CardDescription>
          </CardHeader>
          <CardContent>
            {operations.isPending ? (
              <Skeleton className="h-16 w-full" />
            ) : operations.isError ? (
              <p className="text-sm text-destructive">Could not load operations overview.</p>
            ) : breakers.length === 0 ? (
              <p className="text-sm text-muted-foreground">No circuit-breaker activity recorded.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {breakers.map(([provider, state]) => (
                  <li key={provider} className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium">{provider}</span>
                    <Badge variant={state.state === "open" ? "destructive" : state.state === "half_open" ? "warning" : "success"}>
                      {state.state ?? "closed"}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Wallet className="h-4 w-4" aria-hidden /> Billing operations
            </CardTitle>
            <CardDescription>Reconciliation and pricing readiness.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {operations.isPending ? (
              <Skeleton className="h-16 w-full" />
            ) : (
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <p className="text-xs text-muted-foreground">Pending reservations</p>
                  <p className="text-lg font-semibold tabular-nums">{formatCount(operations.data?.pending_reservations_count)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Failed transactions</p>
                  <p className="text-lg font-semibold tabular-nums">{formatCount(operations.data?.failed_transactions_count)}</p>
                </div>
              </div>
            )}
            {operations.data && operations.data.stale_reservations.length > 0 && (
              <p className="flex items-center gap-2 text-xs text-warning">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden /> {operations.data.stale_reservations.length} stale reservation(s)
              </p>
            )}
            <div className="border-t pt-3">
              <p className="text-xs text-muted-foreground">Pricing readiness</p>
              {pricing.isPending ? (
                <Skeleton className="mt-1 h-6 w-32" />
              ) : pricing.isError ? (
                <p className="text-xs text-destructive">Unavailable</p>
              ) : (
                <p className="text-lg font-semibold tabular-nums">
                  {formatCount(pricing.data?.models_ready)} / {formatCount(pricing.data?.models_total)} models
                </p>
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
