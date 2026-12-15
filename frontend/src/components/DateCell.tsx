import { timeAgo } from "@/lib/money";

/** Relative time with the absolute timestamp on hover/accessibility. */
export function DateCell({ iso }: { iso: string | null | undefined }) {
  if (!iso) return <span className="text-muted-foreground">—</span>;
  const absolute = new Date(iso).toLocaleString();
  return (
    <time dateTime={iso} title={absolute} className="whitespace-nowrap">
      {timeAgo(iso)}
    </time>
  );
}
