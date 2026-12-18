import {
  Activity,
  AlertCircle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  RefreshCw,
  TrendingDown,
  Wallet as WalletIcon,
  Zap,
} from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "@/auth/auth-context";
import { RecentRequestsTable } from "@/components/RecentRequestsTable";
import { UsageTrendChart } from "@/components/UsageTrendChart";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useTransactions } from "@/hooks/use-transactions";
import { fillDaily, formatCompact, formatPercent, useUsageSummary } from "@/hooks/use-usage";
import { useWallet } from "@/hooks/use-wallet";
import { ledgerStats } from "@/lib/ledger";
import { formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

function KpiCard({
  title,
  icon: Icon,
  children,
  hint,
}: {
  title: string;
  icon: typeof WalletIcon;
  children: React.ReactNode;
  hint?: string;
}) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardDescription className="flex items-center gap-2">
          <Icon className="h-4 w-4" aria-hidden /> {title}
        </CardDescription>
        {children}
      </CardHeader>
      {hint && <CardContent className="pt-0 text-xs text-muted-foreground">{hint}</CardContent>}
    </Card>
  );
}

export function UserDashboardPage() {
  const { user } = useAuth();
  const wallet = useWallet();
  const transactions = useTransactions(100);

  const usage = useUsageSummary(7);
  const apiKeys = useApiKeys();

  const stats = useMemo(
    () => ledgerStats(transactions.data?.data ?? []),
    [transactions.data],
  );
  const trend = useMemo(() => fillDaily(usage.data?.daily ?? [], 7), [usage.data]);
  const currency = wallet.data?.currency ?? "INR";

  // Onboarding: hidden once the workspace has made a request.
  const hasKey = (apiKeys.data ?? []).some((key) => !key.name.startsWith("playground-"));
  const hasBalance = Number(wallet.data?.available_balance ?? 0) > 0;
  const hasRequest = (usage.data?.total_requests ?? 0) > 0;
  const showOnboarding = usage.isSuccess && !hasRequest;
  const steps = [
    { title: "Create an API key", body: "For your server or SDK.", to: "/keys", done: hasKey },
    { title: "Check your wallet", body: "Requests are charged from your balance.", to: "/billing", done: hasBalance },
    { title: "Run your first request", body: "Try a model in the Playground.", to: "/playground", done: hasRequest },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
          <p className="text-sm text-muted-foreground">
            Welcome back{user?.fullName ? `, ${user.fullName}` : ""}.
          </p>
        </div>
        <Badge variant="secondary">{user?.tenantName}</Badge>
      </div>

      {showOnboarding && (
        <Card className="border-brand/30 bg-brand/5">
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Get started</CardTitle>
            <CardDescription>Three steps to your first request through the gateway.</CardDescription>
          </CardHeader>
          <CardContent>
            <ol className="grid gap-3 sm:grid-cols-3">
              {steps.map((step, index) => (
                <li key={step.title}>
                  <Link
                    to={step.to}
                    className="flex h-full items-start gap-3 rounded-lg border bg-background p-3 transition-colors hover:bg-accent"
                  >
                    {step.done ? (
                      <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-label="Done" />
                    ) : (
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[11px] font-semibold">
                        {index + 1}
                      </span>
                    )}
                    <span>
                      <span className={cn("block text-sm font-medium", step.done && "text-muted-foreground line-through")}>
                        {step.title}
                      </span>
                      <span className="block text-xs text-muted-foreground">{step.body}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard title="Wallet balance" icon={WalletIcon} hint={`Available ${wallet.data ? formatMoney(wallet.data.available_balance, currency) : "—"} · Reserved ${wallet.data ? formatMoney(wallet.data.reserved_balance, currency) : "—"}`}>
          {wallet.isPending ? (
            <Skeleton className="h-8 w-28" />
          ) : wallet.isError ? (
            <div className="flex items-center gap-2 text-sm text-destructive">
              <AlertCircle className="h-4 w-4" aria-hidden /> Unavailable
            </div>
          ) : (
            <CardTitle className="text-2xl tabular-nums">
              {formatMoney(wallet.data?.balance, currency)}
            </CardTitle>
          )}
        </KpiCard>

        <KpiCard title="Spend this month" icon={TrendingDown} hint="Settlements + debits from the wallet ledger">
          {transactions.isPending ? (
            <Skeleton className="h-8 w-28" />
          ) : transactions.isError ? (
            <div className="flex items-center gap-2 text-sm text-destructive">
              <AlertCircle className="h-4 w-4" aria-hidden /> Unavailable
            </div>
          ) : (
            <CardTitle className="text-2xl tabular-nums">
              {formatMoney(stats.spendThisMonth, currency)}
            </CardTitle>
          )}
        </KpiCard>

        <KpiCard title="Charged requests" icon={Zap} hint="Settlement entries this month">
          {transactions.isPending ? (
            <Skeleton className="h-8 w-16" />
          ) : transactions.isError ? (
            <div className="flex items-center gap-2 text-sm text-destructive">
              <AlertCircle className="h-4 w-4" aria-hidden /> Unavailable
            </div>
          ) : (
            <CardTitle className="text-2xl tabular-nums">{stats.chargedRequests}</CardTitle>
          )}
        </KpiCard>

        <KpiCard
          title="Requests (7 days)"
          icon={Activity}
          hint={usage.data ? `${formatPercent(usage.data.success_rate)} success · ${formatCompact(usage.data.total_tokens)} tokens` : undefined}
        >
          {usage.isPending ? (
            <Skeleton className="h-8 w-16" />
          ) : usage.isError ? (
            <div className="flex items-center gap-2 text-sm text-destructive">
              <AlertCircle className="h-4 w-4" aria-hidden /> Unavailable
            </div>
          ) : (
            <CardTitle className="text-2xl tabular-nums">{formatCompact(usage.data.total_requests)}</CardTitle>
          )}
        </KpiCard>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <BarChart3 className="h-4 w-4" aria-hidden /> Requests (last 7 days)
              </CardTitle>
              <CardDescription>Successful and failed requests per day (UTC).</CardDescription>
            </div>
            <Button asChild variant="ghost" size="sm">
              <Link to="/usage">
                Usage <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {usage.isPending ? (
              <Skeleton className="h-56 w-full" />
            ) : usage.isError ? (
              <div className="flex flex-col items-start gap-2 text-sm text-destructive">
                <span className="flex items-center gap-2">
                  <AlertCircle className="h-4 w-4" aria-hidden /> Could not load usage.
                </span>
                <Button variant="outline" size="sm" onClick={() => usage.refetch()}>
                  <RefreshCw className="h-3 w-3" /> Retry
                </Button>
              </div>
            ) : (
              <UsageTrendChart data={trend} />
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">Top models</CardTitle>
            <CardDescription>By requests in the last 7 days.</CardDescription>
          </CardHeader>
          <CardContent>
            {usage.isPending ? (
              <Skeleton className="h-40 w-full" />
            ) : (usage.data?.models.length ?? 0) === 0 ? (
              <p className="text-sm text-muted-foreground">No model usage yet.</p>
            ) : (
              <ul className="space-y-3">
                {usage.data?.models.slice(0, 5).map((row) => {
                  const share = usage.data.total_requests ? row.requests / usage.data.total_requests : 0;
                  return (
                    <li key={row.model_name ?? "unknown"} className="space-y-1">
                      <div className="flex items-center justify-between gap-2 text-sm">
                        <span className="truncate">{row.model_name ?? "Unknown"}</span>
                        <span className="shrink-0 tabular-nums text-muted-foreground">{row.requests}</span>
                      </div>
                      <div className="h-1.5 rounded-full bg-muted" aria-hidden>
                        <div className="h-1.5 rounded-full bg-brand" style={{ width: `${Math.round(share * 100)}%` }} />
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Recent requests</CardTitle>
          <CardDescription>Your latest calls through the gateway.</CardDescription>
        </CardHeader>
        <CardContent>
          {usage.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : usage.isError ? (
            <p className="text-sm text-destructive">Could not load requests.</p>
          ) : (
            <RecentRequestsTable rows={usage.data.recent_requests.slice(0, 5)} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Recent ledger entries</CardTitle>
          <CardDescription>Credits, reservations, settlements and releases.</CardDescription>
        </CardHeader>
        <CardContent>
          {transactions.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-5 w-full" />
              <Skeleton className="h-5 w-full" />
              <Skeleton className="h-5 w-3/4" />
            </div>
          ) : transactions.isError ? (
            <p className="text-sm text-destructive">Could not load transactions.</p>
          ) : (transactions.data?.data.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">
              No wallet activity yet. Make your first request from the playground.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Type</th>
                    <th className="py-2 pr-4 font-medium">Amount</th>
                    <th className="hidden py-2 pr-4 font-medium sm:table-cell">Reference</th>
                    <th className="py-2 font-medium">Date</th>
                  </tr>
                </thead>
                <tbody>
                  {transactions.data?.data.slice(0, 5).map((entry) => (
                    <tr key={entry.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 capitalize">{entry.transaction_type}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(entry.amount, currency)}</td>
                      <td className="hidden max-w-[16rem] truncate py-2 pr-4 text-xs text-muted-foreground sm:table-cell">
                        {entry.reference_id ?? entry.description ?? "—"}
                      </td>
                      <td className="py-2 text-xs text-muted-foreground">
                        {new Date(entry.created_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
