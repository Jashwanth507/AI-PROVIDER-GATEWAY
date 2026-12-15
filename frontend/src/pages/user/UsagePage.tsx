import { BarChart3, Construction, Search } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { useTransactions } from "@/hooks/use-transactions";
import { formatMoney } from "@/lib/money";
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

  const rows = (ledger.data?.data ?? []).filter((entry) => {
    const created = new Date(entry.created_at);
    if (start && created < new Date(`${start}T00:00:00`)) return false;
    if (end && created > new Date(`${end}T23:59:59`)) return false;
    return true;
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Usage</h1>
        <p className="text-sm text-muted-foreground">
          Ledger activity with date filters, plus request inspection.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Construction className="h-4 w-4 text-muted-foreground" aria-hidden /> Usage analytics
          </CardTitle>
          <CardDescription>
            A tenant-level usage analytics API does not exist yet (admin analytics is
            super-admin only). This screen will light up when it is added.
          </CardDescription>
        </CardHeader>
      </Card>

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
