import { Link } from "react-router-dom";

import { useApiKey } from "@/auth/api-key-context";
import { useWallet } from "@/hooks/use-wallet";
import { formatMoney } from "@/lib/money";

export function BalanceBadge() {
  const { apiKey } = useApiKey();
  const { data, isPending, isError } = useWallet();

  if (!apiKey) {
    return (
      <Link
        to="/keys"
        className="rounded-md border bg-card px-2.5 py-1 text-xs font-medium text-muted-foreground hover:text-foreground"
        title="Wallet endpoints need a gateway API key"
      >
        Connect API key
      </Link>
    );
  }
  if (isPending) {
    return <div className="h-6 w-20 animate-pulse rounded-md bg-muted" aria-label="Loading balance" />;
  }
  if (isError || !data) {
    return (
      <span className="text-xs text-muted-foreground" title="Balance unavailable">
        Balance unavailable
      </span>
    );
  }
  return (
    <span
      className="rounded-md border bg-card px-2.5 py-1 text-xs font-semibold tabular-nums"
      title={`Available: ${formatMoney(data.available_balance, data.currency)} · Reserved: ${formatMoney(data.reserved_balance, data.currency)}`}
    >
      {formatMoney(data.balance, data.currency)}
    </span>
  );
}
