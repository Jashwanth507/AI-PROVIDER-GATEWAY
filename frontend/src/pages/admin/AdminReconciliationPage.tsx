import { AlertCircle, GitPullRequest, RefreshCw } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import {
  useKeepPendingReconciliation,
  useReconciliationDetail,
  useReconciliationList,
  useReleaseReconciliation,
  useSettleReconciliation,
} from "@/hooks/admin";
import { formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 20;

export function AdminReconciliationPage() {
  const [offset, setOffset] = useState(0);
  const list = useReconciliationList(PAGE_SIZE, offset);
  const [selected, setSelected] = useState<string | null>(null);
  const detail = useReconciliationDetail(selected);
  const settle = useSettleReconciliation(selected);
  const release = useReleaseReconciliation(selected);
  const keepPending = useKeepPendingReconciliation(selected);

  const [mode, setMode] = useState<"settle" | "release" | "keep-pending">("settle");
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  const [usageId, setUsageId] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  const notifyError = (error: unknown) => {
    const mapped = mapApiError(error);
    toast.error(mapped.title, { description: mapped.message });
  };

  const submit = async () => {
    try {
      if (mode === "settle") {
        await settle.mutateAsync({ reason, expected_usage_record_id: usageId, confirm: confirmed });
      } else if (mode === "release") {
        await release.mutateAsync({ reason, evidence, confirm: confirmed });
      } else {
        await keepPending.mutateAsync({ reason });
      }
      toast.success("Reconciliation action recorded");
      setReason("");
      setEvidence("");
      setConfirmed(false);
    } catch (error) {
      notifyError(error);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Reconciliation</h1>
        <p className="text-sm text-muted-foreground">
          Requests with ambiguous billing. Settlement uses an existing trusted usage record; tokens are never typed in.
        </p>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <GitPullRequest className="h-4 w-4" aria-hidden /> Queue
            </CardTitle>
            <CardDescription>Newest first.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {list.isPending ? (
              <Skeleton className="h-40 w-full" />
            ) : list.isError ? (
              <div className="flex flex-col items-start gap-2 text-sm text-destructive">
                <span className="flex items-center gap-2">
                  <AlertCircle className="h-4 w-4" aria-hidden /> Could not load the queue.
                </span>
                <Button variant="outline" size="sm" onClick={() => list.refetch()}>
                  <RefreshCw className="h-3 w-3" /> Retry
                </Button>
              </div>
            ) : (list.data?.length ?? 0) === 0 ? (
              <p className="text-sm text-muted-foreground">Nothing to reconcile. 🎉</p>
            ) : (
              <ul className="divide-y text-sm">
                {list.data?.map((item) => (
                  <li key={item.request_id}>
                    <button
                      className={`flex w-full items-center justify-between gap-2 py-2 text-left hover:bg-muted/50 ${selected === item.request_id ? "bg-muted/60" : ""}`}
                      onClick={() => {
                        setSelected(item.request_id);
                        setMode("settle");
                        setConfirmed(false);
                      }}
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-mono text-xs">{item.request_id}</span>
                        <span className="block text-xs text-muted-foreground">
                          {item.requested_model ?? "unknown model"} · {new Date(item.created_at).toLocaleString()}
                        </span>
                      </span>
                      <Badge variant="warning">{item.billing_status ?? "pending"}</Badge>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Offset {offset}</span>
              <div className="flex gap-2">
                <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                  Previous
                </Button>
                <Button variant="outline" size="sm" disabled={(list.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                  Next
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Detail & action</CardTitle>
            <CardDescription>{selected ? selected : "Select a request from the queue."}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!selected ? (
              <p className="text-sm text-muted-foreground">No request selected.</p>
            ) : detail.isPending ? (
              <Skeleton className="h-40 w-full" />
            ) : detail.isError ? (
              <p className="text-sm text-destructive">Could not load this request.</p>
            ) : detail.data ? (
              <>
                <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
                  <div>
                    <p className="text-xs text-muted-foreground">Reservation</p>
                    <p className="font-medium tabular-nums">{formatMoney(detail.data.reservation_amount, detail.data.currency ?? "INR")}</p>
                  </div>
                  <div>
                    <p className="text-xs text-muted-foreground">Calculated charge</p>
                    <p className="font-medium tabular-nums">{detail.data.calculated_charge ? formatMoney(detail.data.calculated_charge, detail.data.currency ?? "INR") : "—"}</p>
                  </div>
                  <div>
                    <p className="text-xs text-muted-foreground">Billing status</p>
                    <p className="font-medium">{detail.data.billing_status ?? "—"}</p>
                  </div>
                  <div className="col-span-2 sm:col-span-3">
                    <p className="text-xs text-muted-foreground">Reason</p>
                    <p className="text-sm">{detail.data.reconciliation_reason ?? "—"}</p>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <Badge variant={detail.data.settlement_allowed ? "success" : "outline"}>
                    settle {detail.data.settlement_allowed ? "allowed" : "blocked"}
                  </Badge>
                  <Badge variant={detail.data.release_allowed ? "success" : "outline"}>
                    release {detail.data.release_allowed ? "allowed" : "blocked"}
                  </Badge>
                  {detail.data.settlement_blocker && <Badge variant="warning">{detail.data.settlement_blocker}</Badge>}
                  {detail.data.release_blocker && <Badge variant="warning">{detail.data.release_blocker}</Badge>}
                </div>

                <div className="flex gap-1 rounded-md border p-1 text-xs">
                  {(["settle", "release", "keep-pending"] as const).map((value) => (
                    <Button key={value} variant={mode === value ? "secondary" : "ghost"} size="sm" className="flex-1 capitalize" onClick={() => { setMode(value); setConfirmed(false); }}>
                      {value}
                    </Button>
                  ))}
                </div>

                <div className="space-y-3">
                  {mode === "settle" && (
                    <div className="space-y-2">
                      <Label htmlFor="r-usage">Expected usage record id</Label>
                      <Input id="r-usage" placeholder="uuid of the trusted usage row" value={usageId || (detail.data.usage?.id ?? "")} onChange={(event) => setUsageId(event.target.value)} />
                      <p className="text-xs text-muted-foreground">Usage record: {detail.data.usage?.id ?? "none attached"}</p>
                    </div>
                  )}
                  {mode === "release" && (
                    <div className="space-y-2">
                      <Label htmlFor="r-evidence">Evidence reference</Label>
                      <Input id="r-evidence" placeholder="Ticket, log id or reason code" value={evidence} onChange={(event) => setEvidence(event.target.value)} />
                    </div>
                  )}
                  <div className="space-y-2">
                    <Label htmlFor="r-reason">Reason</Label>
                    <Input id="r-reason" value={reason} onChange={(event) => setReason(event.target.value)} />
                  </div>
                  {mode !== "keep-pending" && (
                    <label className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs">
                      <input type="checkbox" className="mt-0.5 h-4 w-4 accent-primary" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
                      I confirm this explicit financial action.
                    </label>
                  )}
                  <Button onClick={submit} disabled={settle.isPending || release.isPending || keepPending.isPending || !reason.trim()}>
                    {mode === "settle" ? "Settle request" : mode === "release" ? "Release reservation" : "Keep pending"}
                  </Button>
                </div>
              </>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
