import { AlertCircle, RefreshCw, Webhook } from "lucide-react";
import { useState } from "react";

import { useAdminWebhookDeliveries, useAdminWebhooks } from "@/hooks/admin-management";
import { DateCell } from "@/components/DateCell";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 25;

export function AdminWebhooksPage() {
  const [offset, setOffset] = useState(0);
  const endpoints = useAdminWebhooks(PAGE_SIZE, offset);
  const deliveries = useAdminWebhookDeliveries(PAGE_SIZE, offset);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Webhooks"
        description="Tenant webhook endpoints and delivery attempts (signing secrets are never exposed)."
        crumbs={[{ label: "Admin", to: "/admin" }, { label: "Webhooks" }]}
      />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Webhook className="h-4 w-4" aria-hidden /> Endpoints
          </CardTitle>
          <CardDescription>All tenants.</CardDescription>
        </CardHeader>
        <CardContent>
          {endpoints.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : endpoints.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load endpoints.
              </span>
              <Button variant="outline" size="sm" onClick={() => endpoints.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (endpoints.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No tenant webhook endpoints.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Tenant</th>
                    <th className="py-2 pr-4 font-medium">URL</th>
                    <th className="hidden py-2 pr-4 font-medium lg:table-cell">Events</th>
                    <th className="py-2 pr-4 font-medium">Enabled</th>
                    <th className="py-2 pr-4 font-medium">Deliveries</th>
                    <th className="hidden py-2 font-medium sm:table-cell">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {endpoints.data?.map((endpoint) => (
                    <tr key={endpoint.id} className="border-b last:border-0">
                      <td className="py-2 pr-4">{endpoint.tenant_name}</td>
                      <td className="max-w-[16rem] truncate py-2 pr-4 font-mono text-xs">{endpoint.url}</td>
                      <td className="hidden py-2 pr-4 lg:table-cell">
                        <div className="flex flex-wrap gap-1">
                          {endpoint.events.map((event) => (
                            <Badge key={event} variant="secondary">{event}</Badge>
                          ))}
                        </div>
                      </td>
                      <td className="py-2 pr-4">
                        <Badge variant={endpoint.enabled ? "success" : "outline"}>{endpoint.enabled ? "yes" : "no"}</Badge>
                      </td>
                      <td className="py-2 pr-4 tabular-nums">{endpoint.delivery_count}</td>
                      <td className="hidden py-2 text-xs text-muted-foreground sm:table-cell">
                        <DateCell iso={endpoint.created_at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Recent deliveries</CardTitle>
          <CardDescription>Append-only records of outbound attempts.</CardDescription>
        </CardHeader>
        <CardContent>
          {deliveries.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : deliveries.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load deliveries.
              </span>
              <Button variant="outline" size="sm" onClick={() => deliveries.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (deliveries.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No deliveries yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Tenant</th>
                    <th className="py-2 pr-4 font-medium">Event</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 pr-4 font-medium">Attempts</th>
                    <th className="hidden py-2 pr-4 font-medium md:table-cell">Last error</th>
                    <th className="hidden py-2 font-medium sm:table-cell">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {deliveries.data?.map((delivery) => (
                    <tr key={delivery.id} className="border-b last:border-0">
                      <td className="py-2 pr-4">{delivery.tenant_name}</td>
                      <td className="py-2 pr-4">{delivery.event_type}</td>
                      <td className="py-2 pr-4">
                        <Badge variant={delivery.status === "delivered" ? "success" : delivery.status === "failed" ? "destructive" : "secondary"}>
                          {delivery.status}
                        </Badge>
                      </td>
                      <td className="py-2 pr-4 tabular-nums">{delivery.attempts}</td>
                      <td className="hidden max-w-[18rem] truncate py-2 pr-4 text-xs text-muted-foreground md:table-cell">
                        {delivery.last_error ?? "—"}
                      </td>
                      <td className="hidden py-2 text-xs text-muted-foreground sm:table-cell">
                        <DateCell iso={delivery.created_at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
            <span>Offset {offset}</span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                Previous
              </Button>
              <Button variant="outline" size="sm" disabled={(deliveries.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
