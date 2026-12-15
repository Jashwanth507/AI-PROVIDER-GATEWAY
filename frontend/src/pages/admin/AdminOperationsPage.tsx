import { Activity, AlertTriangle, Bell, RefreshCw, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import { useEvaluateAlerts, useOperationsOverview, useTestAlert } from "@/hooks/admin";
import { formatCount } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export function AdminOperationsPage() {
  const operations = useOperationsOverview();
  const testAlert = useTestAlert();
  const evaluate = useEvaluateAlerts();
  const [lastResult, setLastResult] = useState<Record<string, unknown> | null>(null);

  const notify = (error: unknown) => {
    const mapped = mapApiError(error);
    toast.error(mapped.title, { description: mapped.message });
  };

  const onTest = async () => {
    try {
      const result = await testAlert.mutateAsync();
      setLastResult(result);
      toast.success(result.delivered ? "Test alert delivered" : "Test alert not delivered", {
        description: result.destination_configured
          ? `attempts=${String(result.attempts)}`
          : "No ALERT_WEBHOOK_URL configured on the server",
      });
    } catch (error) {
      notify(error);
    }
  };

  const onEvaluate = async () => {
    try {
      const result = await evaluate.mutateAsync();
      setLastResult(result);
      toast.success("Alert evaluation finished");
    } catch (error) {
      notify(error);
    }
  };

  const breakers = Object.entries(operations.data?.circuit_breakers ?? {}) as Array<[string, { state?: string }]>;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Operations</h1>
        <p className="text-sm text-muted-foreground">Billing backlog, provider circuits and alerting.</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ["Reconciliation required", operations.data?.reconciliation_required_count],
          ["Pending reservations", operations.data?.pending_reservations_count],
          ["Failed transactions", operations.data?.failed_transactions_count],
          ["Stale reservations", operations.data?.stale_reservations.length],
        ].map(([label, value]) => (
          <Card key={String(label)}>
            <CardHeader className="pb-2">
              <CardDescription>{label}</CardDescription>
              {operations.isPending ? (
                <Skeleton className="h-7 w-16" />
              ) : (
                <span className="text-2xl font-semibold tabular-nums">{formatCount(value as number | undefined)}</span>
              )}
            </CardHeader>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <ShieldAlert className="h-4 w-4" aria-hidden /> Circuit breakers
            </CardTitle>
            <CardDescription>Open circuits stop routing to that provider.</CardDescription>
          </CardHeader>
          <CardContent>
            {operations.isPending ? (
              <Skeleton className="h-20 w-full" />
            ) : operations.isError ? (
              <div className="flex flex-col items-start gap-2 text-sm text-destructive">
                <span>Could not load the overview.</span>
                <Button variant="outline" size="sm" onClick={() => operations.refetch()}>
                  <RefreshCw className="h-3 w-3" /> Retry
                </Button>
              </div>
            ) : breakers.length === 0 ? (
              <p className="text-sm text-muted-foreground">No breaker activity.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {breakers.map(([provider, state]) => (
                  <li key={provider} className="flex items-center justify-between gap-2">
                    <span className="truncate">{provider}</span>
                    <Badge variant={state.state === "open" ? "destructive" : "success"}>{state.state ?? "closed"}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Bell className="h-4 w-4" aria-hidden /> Alerts
            </CardTitle>
            <CardDescription>Safe test events only; no financial state is touched.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex flex-wrap gap-2">
              <Button onClick={onTest} disabled={testAlert.isPending}>
                <Bell className="h-4 w-4" /> {testAlert.isPending ? "Sending…" : "Send test alert"}
              </Button>
              <Button variant="outline" onClick={onEvaluate} disabled={evaluate.isPending}>
                <Activity className="h-4 w-4" /> {evaluate.isPending ? "Evaluating…" : "Evaluate alerts"}
              </Button>
            </div>
            {lastResult && (
              <pre className="max-h-56 overflow-auto rounded-md bg-muted p-3 text-xs">{JSON.stringify(lastResult, null, 2)}</pre>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <AlertTriangle className="h-4 w-4" aria-hidden /> Stale reservations
          </CardTitle>
          <CardDescription>Reserved requests older than the stale threshold without finalization.</CardDescription>
        </CardHeader>
        <CardContent>
          {operations.isPending ? (
            <Skeleton className="h-16 w-full" />
          ) : (operations.data?.stale_reservations.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">None.</p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th className="py-2 pr-4 font-medium">Request</th>
                  <th className="py-2 pr-4 font-medium">Age (min)</th>
                  <th className="py-2 font-medium">Reserved</th>
                </tr>
              </thead>
              <tbody>
                {operations.data?.stale_reservations.map((row, index) => (
                  <tr key={index} className="border-b last:border-0">
                    <td className="py-2 pr-4 font-mono text-xs">{String(row.request_id ?? "—")}</td>
                    <td className="py-2 pr-4 tabular-nums">{String(row.age_minutes ?? "—")}</td>
                    <td className="py-2 tabular-nums">{String(row.billing_status ?? "—")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
