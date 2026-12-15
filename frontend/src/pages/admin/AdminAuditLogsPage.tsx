import { AlertCircle, RefreshCw, ScrollText } from "lucide-react";
import { useState } from "react";

import { useAuditLogs, type AuditFilters } from "@/hooks/admin-management";
import { changedFields, formatAuditValue } from "@/lib/audit";
import { DateCell } from "@/components/DateCell";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 25;

export function AdminAuditLogsPage() {
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");
  const [targetType, setTargetType] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [offset, setOffset] = useState(0);

  const filters: AuditFilters = {
    actor: actor || undefined,
    action: action || undefined,
    target_type: targetType || undefined,
    start: start ? new Date(`${start}T00:00:00`).toISOString() : undefined,
    end: end ? new Date(`${end}T23:59:59`).toISOString() : undefined,
  };
  const logs = useAuditLogs(filters, PAGE_SIZE, offset);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Audit Logs"
        description="Every privileged action: wallet changes, pricing, catalogue, routing and tenant status."
        crumbs={[{ label: "Admin", to: "/admin" }, { label: "Audit Logs" }]}
      />

      <Card>
        <CardContent className="space-y-4 p-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="space-y-1">
              <Label htmlFor="au-actor" className="text-xs">Actor</Label>
              <Input id="au-actor" placeholder="email or id" value={actor} onChange={(event) => { setActor(event.target.value); setOffset(0); }} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="au-action" className="text-xs">Action</Label>
              <Input id="au-action" placeholder="wallet.credit" value={action} onChange={(event) => { setAction(event.target.value); setOffset(0); }} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="au-target" className="text-xs">Target type</Label>
              <Input id="au-target" placeholder="wallet, model…" value={targetType} onChange={(event) => { setTargetType(event.target.value); setOffset(0); }} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="au-start" className="text-xs">From</Label>
              <Input id="au-start" type="date" value={start} onChange={(event) => { setStart(event.target.value); setOffset(0); }} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="au-end" className="text-xs">To</Label>
              <Input id="au-end" type="date" value={end} onChange={(event) => { setEnd(event.target.value); setOffset(0); }} />
            </div>
          </div>

          {logs.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-2/3" />
            </div>
          ) : logs.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load audit logs.
              </span>
              <Button variant="outline" size="sm" onClick={() => logs.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (logs.data?.length ?? 0) === 0 ? (
            <div className="flex flex-col items-center gap-2 p-8 text-center">
              <ScrollText className="h-8 w-8 text-muted-foreground" aria-hidden />
              <p className="font-medium">No audit entries</p>
              <p className="text-sm text-muted-foreground">
                Actions like wallet credits, pricing changes or tenant suspension appear here.
              </p>
            </div>
          ) : (
            <ul className="divide-y">
              {logs.data?.map((entry) => {
                const changes = changedFields(entry.before, entry.after);
                return (
                  <li key={entry.id} className="py-3">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <Badge variant="secondary">{entry.action}</Badge>
                      <span className="font-medium">{entry.actor_email ?? "system"}</span>
                      <span className="text-xs text-muted-foreground">
                        {entry.target_type} <span className="font-mono">{entry.target_id.slice(0, 12)}…</span>
                      </span>
                      <span className="ml-auto text-xs text-muted-foreground">
                        <DateCell iso={entry.created_at} />
                      </span>
                    </div>
                    {changes.length > 0 && (
                      <details className="mt-1.5 text-xs">
                        <summary className="cursor-pointer text-muted-foreground">
                          {changes.length} change{changes.length === 1 ? "" : "s"}
                        </summary>
                        <div className="mt-1.5 space-y-1 rounded-md bg-muted/40 p-2">
                          {changes.map((change) => (
                            <div key={change.field} className="flex flex-wrap items-baseline gap-1.5">
                              <span className="font-medium">{change.field}:</span>
                              <span className="text-destructive line-through">{formatAuditValue(change.before)}</span>
                              <span aria-hidden>→</span>
                              <span className="text-success">{formatAuditValue(change.after)}</span>
                            </div>
                          ))}
                        </div>
                      </details>
                    )}
                    {entry.request_id && (
                      <p className="mt-1 font-mono text-[11px] text-muted-foreground">request {entry.request_id}</p>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Offset {offset}</span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                Previous
              </Button>
              <Button variant="outline" size="sm" disabled={(logs.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
