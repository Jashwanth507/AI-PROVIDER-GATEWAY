import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import type { UsageSummary } from "@/hooks/use-usage";
import { formatMoney } from "@/lib/money";

function statusBadge(row: UsageSummary["recent_requests"][number]) {
  const failed = row.status_code >= 400 || row.stream_status === "failed";
  if (failed) return <Badge variant="destructive">{row.error_type ?? row.status_code}</Badge>;
  if (row.stream_status === "interrupted") return <Badge variant="warning">interrupted</Badge>;
  return <Badge variant="success">{row.status_code}</Badge>;
}

export function RecentRequestsTable({ rows }: { rows: UsageSummary["recent_requests"] }) {
  if (rows.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No requests yet. Run one from the{" "}
        <Link to="/playground" className="font-medium text-foreground underline underline-offset-4">
          Playground
        </Link>{" "}
        or with an API key.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
            <th scope="col" className="py-2 pr-4 font-medium">Request</th>
            <th scope="col" className="py-2 pr-4 font-medium">Model</th>
            <th scope="col" className="py-2 pr-4 font-medium">Status</th>
            <th scope="col" className="hidden py-2 pr-4 text-right font-medium sm:table-cell">Latency</th>
            <th scope="col" className="py-2 pr-4 text-right font-medium">Charge</th>
            <th scope="col" className="hidden py-2 font-medium md:table-cell">Time</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.request_id} className="border-b last:border-0">
              <td className="max-w-[10rem] truncate py-2 pr-4 font-mono text-xs">
                <Link to={`/requests/${encodeURIComponent(row.request_id)}`} className="hover:underline">
                  {row.request_id}
                </Link>
              </td>
              <td className="max-w-[12rem] truncate py-2 pr-4">{row.model_name ?? "—"}</td>
              <td className="py-2 pr-4">{statusBadge(row)}</td>
              <td className="hidden py-2 pr-4 text-right tabular-nums text-muted-foreground sm:table-cell">
                {row.latency_ms} ms
              </td>
              <td className="py-2 pr-4 text-right tabular-nums">
                {row.developer_charge ? formatMoney(row.developer_charge, row.currency ?? "INR") : "—"}
              </td>
              <td className="hidden py-2 text-xs text-muted-foreground md:table-cell">
                {new Date(row.created_at).toLocaleString()}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
