import { AlertCircle, CreditCard, RefreshCw } from "lucide-react";
import { useState } from "react";

import { useAdminPayments } from "@/hooks/admin";
import { formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 20;

export function AdminPaymentsPage() {
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const payments = useAdminPayments(status, PAGE_SIZE, offset);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Payments</h1>
        <p className="text-sm text-muted-foreground">All top-up orders across tenants.</p>
      </div>

      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <CreditCard className="h-4 w-4" aria-hidden /> Payment orders
            </CardTitle>
            <CardDescription>Newest first · page size {PAGE_SIZE}</CardDescription>
          </div>
          <select
            aria-label="Filter by status"
            className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            {["created", "pending", "paid", "failed", "refunded"].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </CardHeader>
        <CardContent className="space-y-3">
          {payments.isPending ? (
            <Skeleton className="h-40 w-full" />
          ) : payments.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load payments.
              </span>
              <Button variant="outline" size="sm" onClick={() => payments.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (payments.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No payment orders for this filter.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Receipt</th>
                    <th className="py-2 pr-4 font-medium">Amount</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="hidden py-2 pr-4 font-medium lg:table-cell">Tenant</th>
                    <th className="hidden py-2 pr-4 font-medium md:table-cell">Provider order</th>
                    <th className="py-2 font-medium">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {payments.data?.map((payment) => (
                    <tr key={payment.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 font-mono text-xs">{payment.receipt}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(payment.amount, payment.currency)}</td>
                      <td className="py-2 pr-4">
                        <Badge variant={payment.status === "paid" ? "success" : payment.status === "failed" ? "destructive" : "secondary"}>
                          {payment.status}
                        </Badge>
                      </td>
                      <td className="hidden py-2 pr-4 font-mono text-xs lg:table-cell">{payment.tenant_id.slice(0, 8)}…</td>
                      <td className="hidden max-w-[14rem] truncate py-2 pr-4 font-mono text-xs md:table-cell">{payment.provider_order_id}</td>
                      <td className="py-2 text-xs text-muted-foreground">{new Date(payment.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Offset {offset}</span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                Previous
              </Button>
              <Button variant="outline" size="sm" disabled={(payments.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
