import { AlertCircle, BarChart3, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import {
  useAnalyticsErrors,
  useAnalyticsLatency,
  useAnalyticsModels,
  useAnalyticsOverview,
  useAnalyticsProviders,
  useAnalyticsUsage,
} from "@/hooks/admin";
import { formatCount, formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex flex-col items-start gap-2 text-sm text-destructive">
      <span className="flex items-center gap-2">
        <AlertCircle className="h-4 w-4" aria-hidden /> {message}
      </span>
      <Button variant="outline" size="sm" onClick={onRetry}>
        <RefreshCw className="h-3 w-3" /> Retry
      </Button>
    </div>
  );
}

function MoneyCell({ rows }: { rows: { currency: string; total: string }[] | null | undefined }) {
  if (!rows?.length) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="tabular-nums">
      {rows.map((row) => formatMoney(row.total, row.currency)).join(" · ")}
    </span>
  );
}

export function AdminAnalyticsPage() {
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const range = { start: start || undefined, end: end || undefined };

  const overview = useAnalyticsOverview(range);
  const usage = useAnalyticsUsage(range, 20, 0);
  const models = useAnalyticsModels(range, 10);
  const providers = useAnalyticsProviders(range, 10);
  const latency = useAnalyticsLatency(range);
  const errors = useAnalyticsErrors(range);

  const usageChart = (usage.data ?? []).map((row) => ({
    name: row.model_name ?? row.provider_name ?? "unknown",
    tokens: row.total_tokens,
    requests: row.requests,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Analytics</h1>
          <p className="text-sm text-muted-foreground">Platform-wide usage, latency and errors.</p>
        </div>
        <div className="flex items-end gap-2">
          <div className="space-y-1">
            <Label htmlFor="a-start" className="text-xs">From</Label>
            <Input id="a-start" type="date" className="h-8 w-36" value={start} onChange={(event) => setStart(event.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="a-end" className="text-xs">To</Label>
            <Input id="a-end" type="date" className="h-8 w-36" value={end} onChange={(event) => setEnd(event.target.value)} />
          </div>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Requests</CardDescription>
            {overview.isPending ? <Skeleton className="h-7 w-20" /> : <span className="text-2xl font-semibold tabular-nums">{formatCount(overview.data?.total_requests)}</span>}
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Tokens</CardDescription>
            {overview.isPending ? <Skeleton className="h-7 w-20" /> : <span className="text-2xl font-semibold tabular-nums">{formatCount(overview.data?.total_tokens)}</span>}
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Avg latency</CardDescription>
            {latency.isPending ? <Skeleton className="h-7 w-20" /> : <span className="text-2xl font-semibold tabular-nums">{latency.data?.average_ms === undefined ? "—" : `${Math.round(Number(latency.data.average_ms))} ms`}</span>}
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Developer charges</CardDescription>
            {overview.isPending ? <Skeleton className="h-7 w-28" /> : <div className="text-lg font-semibold"><MoneyCell rows={overview.data?.developer_charges_by_currency} /></div>}
          </CardHeader>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <BarChart3 className="h-4 w-4" aria-hidden /> Tokens by model / provider
          </CardTitle>
          <CardDescription>Top rows from the usage breakdown.</CardDescription>
        </CardHeader>
        <CardContent>
          {usage.isPending ? (
            <Skeleton className="h-60 w-full" />
          ) : usage.isError ? (
            <ErrorState message="Could not load usage." onRetry={() => usage.refetch()} />
          ) : usageChart.length === 0 ? (
            <p className="text-sm text-muted-foreground">No usage in this range.</p>
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={usageChart}>
                  <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                  <XAxis dataKey="name" tickLine={false} axisLine={false} fontSize={11} interval={0} angle={-15} height={50} textAnchor="end" />
                  <YAxis tickLine={false} axisLine={false} fontSize={11} width={60} />
                  <Tooltip
                    cursor={{ fill: "hsl(var(--muted))" }}
                    contentStyle={{ background: "hsl(var(--popover))", border: "1px solid hsl(var(--border))", borderRadius: 8, fontSize: 12 }}
                  />
                  <Bar dataKey="tokens" name="Tokens" fill="hsl(var(--primary))" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Models</CardTitle>
          </CardHeader>
          <CardContent>
            {models.isPending ? (
              <Skeleton className="h-32 w-full" />
            ) : models.isError ? (
              <ErrorState message="Could not load models." onRetry={() => models.refetch()} />
            ) : (models.data?.length ?? 0) === 0 ? (
              <p className="text-sm text-muted-foreground">No model activity.</p>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Model</th>
                    <th className="py-2 pr-4 font-medium">Requests</th>
                    <th className="py-2 font-medium">Charges</th>
                  </tr>
                </thead>
                <tbody>
                  {models.data?.slice(0, 10).map((row, index) => (
                    <tr key={index} className="border-b last:border-0">
                      <td className="max-w-[14rem] truncate py-2 pr-4">{String(row.model_name ?? "—")}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatCount(Number(row.requests ?? 0))}</td>
                      <td className="py-2"><MoneyCell rows={row.developer_charges_by_currency as { currency: string; total: string }[] | undefined} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Providers</CardTitle>
          </CardHeader>
          <CardContent>
            {providers.isPending ? (
              <Skeleton className="h-32 w-full" />
            ) : providers.isError ? (
              <ErrorState message="Could not load providers." onRetry={() => providers.refetch()} />
            ) : (providers.data?.length ?? 0) === 0 ? (
              <p className="text-sm text-muted-foreground">No provider activity.</p>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Provider</th>
                    <th className="py-2 pr-4 font-medium">Requests</th>
                    <th className="py-2 font-medium">Provider costs</th>
                  </tr>
                </thead>
                <tbody>
                  {providers.data?.slice(0, 10).map((row, index) => (
                    <tr key={index} className="border-b last:border-0">
                      <td className="max-w-[14rem] truncate py-2 pr-4">{String(row.provider_name ?? "—")}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatCount(Number(row.requests ?? 0))}</td>
                      <td className="py-2"><MoneyCell rows={row.provider_costs_by_currency as { currency: string; total: string }[] | undefined} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Errors</CardTitle>
        </CardHeader>
        <CardContent>
          {errors.isPending ? (
            <Skeleton className="h-16 w-full" />
          ) : errors.isError ? (
            <ErrorState message="Could not load errors." onRetry={() => errors.refetch()} />
          ) : (
            <div className="flex flex-wrap gap-6 text-sm">
              <div>
                <p className="text-xs text-muted-foreground">Timeouts</p>
                <p className="text-lg font-semibold tabular-nums">{formatCount(Number(errors.data?.timeout_count ?? 0))}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Timeout rate</p>
                <p className="text-lg font-semibold tabular-nums">
                  {errors.data?.timeout_rate === undefined ? "—" : `${(Number(errors.data.timeout_rate) * 100).toFixed(1)}%`}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">By status code</p>
                <div className="flex flex-wrap gap-1 pt-1">
                  {((errors.data?.by_status_code as Array<{ status_code: number; count: number }> | undefined) ?? []).map((row) => (
                    <Badge key={row.status_code} variant={row.status_code >= 500 ? "destructive" : "secondary"}>
                      {row.status_code}: {row.count}
                    </Badge>
                  ))}
                  {(errors.data?.by_status_code as unknown[] | undefined)?.length ? null : (
                    <span className="text-xs text-muted-foreground">none</span>
                  )}
                </div>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
