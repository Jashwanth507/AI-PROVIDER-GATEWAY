import {
  AlertCircle,
  BarChart3,
  RefreshCw,
  TrendingDown,
  Wallet as WalletIcon,
  Zap,
} from "lucide-react";
import { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { useAuth } from "@/auth/auth-context";
import { useTransactions } from "@/hooks/use-transactions";
import { useWallet } from "@/hooks/use-wallet";
import { ledgerStats, chartDomain } from "@/lib/ledger";
import { formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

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

  const stats = useMemo(
    () => ledgerStats(transactions.data?.data ?? []),
    [transactions.data],
  );
  const chartData = useMemo(
    () => stats.daily.map((day) => ({ label: day.label, value: Number(day.micros) / 1e6 })),
    [stats.daily],
  );
  const chartRange = useMemo(() => chartDomain(chartData.map((point) => point.value)), [chartData]);
  const currency = wallet.data?.currency ?? "INR";
  const truncated = (transactions.data?.data.length ?? 0) >= 100;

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

        <KpiCard title="Account" icon={BarChart3}>
          <CardTitle className="truncate text-base">{user?.email}</CardTitle>
        </KpiCard>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <BarChart3 className="h-4 w-4" aria-hidden /> Daily spend (last 7 days)
          </CardTitle>
          <CardDescription>
            From wallet ledger entries{truncated ? " (latest 100 entries only)" : ""}.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {transactions.isPending ? (
            <Skeleton className="h-56 w-full" />
          ) : transactions.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load ledger data.
              </span>
              <Button variant="outline" size="sm" onClick={() => transactions.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                  <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} />
                  <YAxis
                    domain={chartRange}
                    tickLine={false}
                    axisLine={false}
                    fontSize={12}
                    width={48}
                    tickFormatter={(value: number) =>
                      value === 0 ? "0" : formatMoney(String(value), currency, { showSymbol: false })
                    }
                  />
                  <Tooltip
                    cursor={{ fill: "hsl(var(--muted))" }}
                    formatter={(value) =>
                      formatMoney(typeof value === "number" ? value.toFixed(6) : String(value), currency)
                    }
                    contentStyle={{
                      background: "hsl(var(--popover))",
                      border: "1px solid hsl(var(--border))",
                      borderRadius: 8,
                      fontSize: 12,
                      color: "hsl(var(--popover-foreground))",
                    }}
                  />
                  <Bar dataKey="value" fill="hsl(var(--primary))" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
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
                  {transactions.data?.data.slice(0, 8).map((entry) => (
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
