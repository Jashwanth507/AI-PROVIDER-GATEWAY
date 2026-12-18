import {
  Activity,
  AlertCircle,
  BarChart3,
  CheckCircle2,
  Hash,
  RefreshCw,
  Search,
  Timer,
  Wallet,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { useTransactions } from "@/hooks/use-transactions";
import { KpiCard } from "@/components/KpiCard";
import { PageHeader } from "@/components/PageHeader";
import { RecentRequestsTable } from "@/components/RecentRequestsTable";
import { UsageTrendChart } from "@/components/UsageTrendChart";
import { Badge } from "@/components/ui/badge";
import { chargeIn, fillDaily, formatCompact, formatPercent, useUsageSummary } from "@/hooks/use-usage";
import { formatMoney } from "@/lib/money";
import { cn } from "@/lib/utils";

const RANGES = [7, 30, 90] as const;
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

export function UsagePage() {
  const navigate = useNavigate();
  const ledger = useTransactions(100, 0);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [requestLookup, setRequestLookup] = useState("");
  const [days, setDays] = useState<(typeof RANGES)[number]>(30);
  const summary = useUsageSummary(days);
  const data = summary.data;
  const spend = data ? chargeIn(data.charges_by_currency, "INR") : null;
  const trend = useMemo(() => fillDaily(data?.daily ?? [], days), [data, days]);

  const rows = (ledger.data?.data ?? []).filter((entry) => {
    const created = new Date(entry.created_at);
    if (start && created < new Date(`${start}T00:00:00`)) return false;
    if (end && created > new Date(`${end}T23:59:59`)) return false;
    return true;
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Usage"
        description="Requests, tokens and spend for your workspace."
        actions={
          <div className="inline-flex rounded-md border p-0.5" role="group" aria-label="Time range">
            {RANGES.map((range) => (
              <button
                key={range}
                type="button"
                onClick={() => setDays(range)}
                aria-pressed={days === range}
                className={cn(
                  "rounded px-3 py-1 text-xs font-medium transition-colors",
                  days === range ? "bg-secondary text-secondary-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {range} days
              </button>
            ))}
          </div>
        }
      />

      {summary.isError ? (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3 p-6 text-sm">
            <span className="flex items-center gap-2 text-destructive">
              <AlertCircle className="h-4 w-4" aria-hidden /> Could not load usage.
            </span>
            <Button variant="outline" size="sm" onClick={() => summary.refetch()}>
              <RefreshCw className="h-3 w-3" /> Retry
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <KpiCard title="Requests" icon={Activity}>
              {data ? <CardTitle className="text-2xl tabular-nums">{formatCompact(data.total_requests)}</CardTitle> : <Skeleton className="h-8 w-20" />}
            </KpiCard>
            <KpiCard title="Success rate" icon={CheckCircle2} hint={data ? `${data.failed_requests} failed` : undefined}>
              {data ? <CardTitle className="text-2xl tabular-nums">{formatPercent(data.success_rate)}</CardTitle> : <Skeleton className="h-8 w-20" />}
            </KpiCard>
            <KpiCard
              title="Tokens"
              icon={Hash}
              hint={data ? `${formatCompact(data.input_tokens)} in · ${formatCompact(data.output_tokens)} out` : undefined}
            >
              {data ? <CardTitle className="text-2xl tabular-nums">{formatCompact(data.total_tokens)}</CardTitle> : <Skeleton className="h-8 w-20" />}
            </KpiCard>
            <KpiCard title="Spend" icon={Wallet}>
              {data ? (
                <CardTitle className="text-2xl tabular-nums">
                  {spend ? formatMoney(spend.total, spend.currency) : formatMoney("0", "INR")}
                </CardTitle>
              ) : (
                <Skeleton className="h-8 w-20" />
              )}
            </KpiCard>
            <KpiCard title="Avg latency" icon={Timer}>
              {data ? (
                <CardTitle className="text-2xl tabular-nums">
                  {data.average_latency_ms === null ? "—" : `${Math.round(data.average_latency_ms)} ms`}
                </CardTitle>
              ) : (
                <Skeleton className="h-8 w-20" />
              )}
            </KpiCard>
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Daily requests</CardTitle>
              <CardDescription>Successful and failed requests per day (UTC).</CardDescription>
            </CardHeader>
            <CardContent>
              {data ? <UsageTrendChart data={trend} /> : <Skeleton className="h-56 w-full" />}
            </CardContent>
          </Card>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle className="text-base">By model</CardTitle>
                <CardDescription>Your most used models in this period.</CardDescription>
              </CardHeader>
              <CardContent>
                {!data ? (
                  <Skeleton className="h-24 w-full" />
                ) : data.models.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No model usage in this period.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                          <th scope="col" className="py-2 pr-4 font-medium">Model</th>
                          <th scope="col" className="py-2 pr-4 text-right font-medium">Requests</th>
                          <th scope="col" className="hidden py-2 pr-4 text-right font-medium sm:table-cell">Success</th>
                          <th scope="col" className="py-2 pr-4 text-right font-medium">Tokens</th>
                          <th scope="col" className="py-2 text-right font-medium">Spend</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.models.map((row) => {
                          const charge = chargeIn(row.charges_by_currency);
                          const share = data.total_requests ? row.requests / data.total_requests : 0;
                          return (
                            <tr key={row.model_name ?? "unknown"} className="border-b last:border-0">
                              <td className="py-2 pr-4">
                                <span className="block max-w-[14rem] truncate">{row.model_name ?? "Unknown"}</span>
                                <span className="mt-1 block h-1 w-full max-w-[14rem] rounded-full bg-muted" aria-hidden>
                                  <span className="block h-1 rounded-full bg-brand" style={{ width: `${Math.round(share * 100)}%` }} />
                                </span>
                              </td>
                              <td className="py-2 pr-4 text-right tabular-nums">{row.requests}</td>
                              <td className="hidden py-2 pr-4 text-right tabular-nums sm:table-cell">{formatPercent(row.success_rate)}</td>
                              <td className="py-2 pr-4 text-right tabular-nums">{formatCompact(row.total_tokens)}</td>
                              <td className="py-2 text-right tabular-nums">{charge ? formatMoney(charge.total, charge.currency) : "—"}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Errors</CardTitle>
                <CardDescription>Failed requests by type.</CardDescription>
              </CardHeader>
              <CardContent>
                {!data ? (
                  <Skeleton className="h-24 w-full" />
                ) : data.errors_by_type.length === 0 ? (
                  <p className="flex items-center gap-2 text-sm text-muted-foreground">
                    <CheckCircle2 className="h-4 w-4 text-success" aria-hidden /> No errors in this period.
                  </p>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {data.errors_by_type.map((row) => (
                      <li key={row.error_type} className="flex items-center justify-between gap-2">
                        <span className="truncate font-mono text-xs">{row.error_type}</span>
                        <Badge variant="destructive">{row.count}</Badge>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Recent requests</CardTitle>
              <CardDescription>Your latest 10 requests. Select one to inspect it.</CardDescription>
            </CardHeader>
            <CardContent>
              {data ? <RecentRequestsTable rows={data.recent_requests} /> : <Skeleton className="h-24 w-full" />}
            </CardContent>
          </Card>
        </>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Look up a request</CardTitle>
          <CardDescription>
            Inspect one of your requests by gateway request id (e.g. `gw_…`).
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="w-full space-y-2">
            <Label htmlFor="request-lookup">Request id</Label>
            <Input
              id="request-lookup"
              placeholder="gw_0123456789abcdef"
              value={requestLookup}
              onChange={(event) => setRequestLookup(event.target.value)}
            />
          </div>
          <Button
            disabled={!requestLookup.trim()}
            onClick={() => navigate(`/requests/${encodeURIComponent(requestLookup.trim())}`)}
          >
            <Search className="h-4 w-4" /> Inspect
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row flex-wrap items-end justify-between gap-3 space-y-0">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <BarChart3 className="h-4 w-4" aria-hidden /> Ledger activity
            </CardTitle>
            <CardDescription>Filter the latest 100 ledger entries by date.</CardDescription>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <div className="space-y-1">
              <Label htmlFor="start-date" className="text-xs">From</Label>
              <Input id="start-date" type="date" className="h-8 w-36" value={start} onChange={(event) => setStart(event.target.value)} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="end-date" className="text-xs">To</Label>
              <Input id="end-date" type="date" className="h-8 w-36" value={end} onChange={(event) => setEnd(event.target.value)} />
            </div>
            {(start || end) && (
              <Button variant="ghost" size="sm" onClick={() => { setStart(""); setEnd(""); }}>
                Clear
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {ledger.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : ledger.isError ? (
            <p className="text-sm text-destructive">Could not load ledger entries.</p>
          ) : rows.length === 0 ? (
            <p className="text-sm text-muted-foreground">No entries in this range.</p>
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
                  {rows.map((entry) => (
                    <tr key={entry.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 capitalize">{entry.transaction_type}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(entry.amount)}</td>
                      <td className="hidden max-w-[18rem] truncate py-2 pr-4 font-mono text-xs md:table-cell">
                        {entry.reference_id ?? entry.description ?? "—"}
                      </td>
                      <td className="py-2 text-xs text-muted-foreground">{new Date(entry.created_at).toLocaleString()}</td>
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
