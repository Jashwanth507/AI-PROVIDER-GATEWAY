import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ArrowLeft, RefreshCw } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { apiRequest } from "@/api/client";
import { isApiError } from "@/api/errors";
import { useApiKey } from "@/auth/api-key-context";
import { formatCount, formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

interface MoneyOut {
  amount?: string;
  currency?: string;
}

interface RequestDetail {
  request: {
    request_id: string;
    requested_model?: string | null;
    served_model?: string | null;
    provider_name?: string | null;
    status_code: number;
    stream_status?: string | null;
    billing_status?: string | null;
    developer_charge?: MoneyOut | null;
    currency?: string | null;
    pricing_version?: number | null;
    latency_ms: number;
    error_type?: string | null;
    upstream_request_id?: string | null;
    usage_complete?: boolean | null;
    created_at: string;
  };
  usage?: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    total_cost?: MoneyOut | null;
    provider_total_cost?: MoneyOut | null;
    currency?: string | null;
    pricing_version?: number | null;
  } | null;
  ledger: Array<{
    id: string;
    transaction_type: string;
    amount: MoneyOut;
    status: string;
    idempotency_key: string;
    created_at: string;
  }>;
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium">{value ?? "—"}</dd>
    </div>
  );
}

export function RequestDetailPage() {
  const { requestId = "" } = useParams();
  const { apiKey } = useApiKey();
  const detail = useQuery({
    queryKey: ["request-detail", requestId, Boolean(apiKey)],
    queryFn: () => apiRequest<RequestDetail>(`/v1/requests/${encodeURIComponent(requestId)}`, { token: apiKey }),
    enabled: Boolean(apiKey && requestId),
    retry: false,
  });

  const notFound = detail.isError && isApiError(detail.error) && detail.error.status === 404;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex items-center gap-3">
        <Button asChild variant="ghost" size="sm">
          <Link to="/usage">
            <ArrowLeft className="h-4 w-4" /> Usage
          </Link>
        </Button>
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Request detail</h1>
          <p className="font-mono text-xs text-muted-foreground">{requestId}</p>
        </div>
      </div>

      {detail.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : notFound ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-2 p-10 text-center">
            <AlertCircle className="h-8 w-8 text-muted-foreground" aria-hidden />
            <p className="font-medium">Request not found</p>
            <p className="text-sm text-muted-foreground">
              It does not exist or belongs to another tenant.
            </p>
          </CardContent>
        </Card>
      ) : detail.isError ? (
        <Card>
          <CardContent className="flex flex-col items-start gap-3 p-6 text-sm text-destructive">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4" aria-hidden /> Could not load the request.
            </span>
            <Button variant="outline" size="sm" onClick={() => detail.refetch()}>
              <RefreshCw className="h-3 w-3" /> Retry
            </Button>
          </CardContent>
        </Card>
      ) : detail.data ? (
        <>
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <div>
                <CardTitle className="text-base">Request</CardTitle>
                <CardDescription>{new Date(detail.data.request.created_at).toLocaleString()}</CardDescription>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Badge variant={detail.data.request.status_code < 400 ? "success" : "destructive"}>
                  HTTP {detail.data.request.status_code}
                </Badge>
                {detail.data.request.billing_status && (
                  <Badge variant="secondary">{detail.data.request.billing_status}</Badge>
                )}
                {detail.data.request.stream_status && (
                  <Badge variant="outline">stream {detail.data.request.stream_status}</Badge>
                )}
              </div>
            </CardHeader>
            <CardContent>
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                <Field label="Requested model" value={detail.data.request.requested_model} />
                <Field label="Served model" value={detail.data.request.served_model} />
                <Field label="Provider" value={detail.data.request.provider_name} />
                <Field label="Latency" value={`${formatCount(detail.data.request.latency_ms)} ms`} />
                <Field label="Pricing version" value={detail.data.request.pricing_version ?? "—"} />
                <Field
                  label="Developer charge"
                  value={
                    detail.data.request.developer_charge?.amount
                      ? formatMoney(detail.data.request.developer_charge.amount, detail.data.request.developer_charge.currency ?? detail.data.request.currency ?? "INR")
                      : "—"
                  }
                />
                <Field label="Upstream request" value={<span className="font-mono text-xs">{detail.data.request.upstream_request_id ?? "—"}</span>} />
                <Field label="Usage complete" value={detail.data.request.usage_complete === null ? "—" : String(detail.data.request.usage_complete)} />
                <Field label="Error type" value={detail.data.request.error_type} />
              </dl>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Usage</CardTitle>
            </CardHeader>
            <CardContent>
              {detail.data.usage ? (
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  <Field label="Input tokens" value={formatCount(detail.data.usage.input_tokens)} />
                  <Field label="Output tokens" value={formatCount(detail.data.usage.output_tokens)} />
                  <Field label="Total tokens" value={formatCount(detail.data.usage.total_tokens)} />
                  <Field
                    label="Total cost"
                    value={
                      detail.data.usage.total_cost?.amount
                        ? formatMoney(detail.data.usage.total_cost.amount, detail.data.usage.total_cost.currency ?? "INR")
                        : "—"
                    }
                  />
                </dl>
              ) : (
                <p className="text-sm text-muted-foreground">
                  No usage recorded for this request (failed or not yet finalized).
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Ledger</CardTitle>
              <CardDescription>Wallet entries tied to this request.</CardDescription>
            </CardHeader>
            <CardContent>
              {detail.data.ledger.length === 0 ? (
                <p className="text-sm text-muted-foreground">No ledger entries.</p>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                      <th className="py-2 pr-4 font-medium">Type</th>
                      <th className="py-2 pr-4 font-medium">Amount</th>
                      <th className="py-2 pr-4 font-medium">Status</th>
                      <th className="py-2 font-medium">Date</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.data.ledger.map((entry) => (
                      <tr key={entry.id} className="border-b last:border-0">
                        <td className="py-2 pr-4 capitalize">{entry.transaction_type}</td>
                        <td className="py-2 pr-4 tabular-nums">
                          {formatMoney(entry.amount.amount, entry.amount.currency ?? "INR")}
                        </td>
                        <td className="py-2 pr-4">
                          <Badge variant="secondary">{entry.status}</Badge>
                        </td>
                        <td className="py-2 text-xs text-muted-foreground">{new Date(entry.created_at).toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
