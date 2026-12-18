import { AlertCircle, CreditCard, Plus, RefreshCw, Wallet as WalletIcon } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { ApiError, mapApiError } from "@/api/errors";
import { useCreateTopup, useTopups } from "@/hooks/use-topups";
import { useReservations, useTransactions } from "@/hooks/use-transactions";
import { useWallet } from "@/hooks/use-wallet";
import { formatMoney } from "@/lib/money";
import { openCheckout } from "@/lib/razorpay";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 50;

const PRESET_AMOUNTS = ["100", "500", "1000", "2500"] as const;

const LEDGER_TYPES = ["all", "credit", "debit", "reservation", "release", "settlement"] as const;

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex flex-col items-start gap-2 p-1 text-sm text-destructive">
      <span className="flex items-center gap-2">
        <AlertCircle className="h-4 w-4" aria-hidden /> {message}
      </span>
      <Button variant="outline" size="sm" onClick={onRetry}>
        <RefreshCw className="h-3 w-3" /> Retry
      </Button>
    </div>
  );
}

export function BillingPage() {
  const wallet = useWallet();
  const topups = useTopups();
  const createTopup = useCreateTopup();
  const [ledgerOffset, setLedgerOffset] = useState(0);
  const [ledgerType, setLedgerType] = useState<(typeof LEDGER_TYPES)[number]>("all");
  const ledger = useTransactions(100, ledgerOffset);
  const reservations = useReservations(PAGE_SIZE, 0);
  const [amount, setAmount] = useState("100");
  const [paymentsUnconfigured, setPaymentsUnconfigured] = useState(false);

  const currency = wallet.data?.currency ?? "INR";

  const filteredLedger = useMemo(() => {
    const rows = ledger.data?.data ?? [];
    return ledgerType === "all" ? rows : rows.filter((row) => row.transaction_type === ledgerType);
  }, [ledger.data, ledgerType]);

  const startTopup = async () => {
    const parsed = Number(amount);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      toast.error("Enter a valid amount");
      return;
    }
    try {
      const order = await createTopup.mutateAsync({ amount: parsed });
      if (!order.key_id) {
        toast.error("Payments not configured", {
          description: "Razorpay keys are missing on the server; ask the operator to configure them.",
        });
        return;
      }
      const opened = await openCheckout({
        keyId: order.key_id,
        orderId: order.provider_order_id,
        amountMinor: order.amount_minor,
        currency: order.currency,
        onSuccess: (paymentId) => {
          toast.success("Payment submitted", {
            description: `Payment ${paymentId} will credit your wallet after the verified webhook.`,
          });
          wallet.refetch();
          topups.refetch();
        },
        onDismiss: () => toast.info("Checkout closed"),
      });
      if (!opened) toast.error("Could not load Razorpay checkout (network blocked?)");
    } catch (error) {
      const mapped = mapApiError(error);
      if (error instanceof ApiError && error.status === 503) {
        setPaymentsUnconfigured(true);
        toast.info("Payments not configured", {
          description: "Razorpay keys are missing on the server; top-ups are unavailable.",
        });
        return;
      }
      toast.error(mapped.title, {
        description: mapped.requestId ? `${mapped.message} (request ${mapped.requestId})` : mapped.message,
      });
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Billing</h1>
        <p className="text-sm text-muted-foreground">
          Prepaid wallet, top-ups, payment receipts and the immutable ledger.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Balance</CardDescription>
            {wallet.isPending ? <Skeleton className="h-7 w-24" /> : wallet.isError ? <span className="text-sm text-destructive">Unavailable</span> : <CardTitle className="text-2xl tabular-nums">{formatMoney(wallet.data?.balance, currency)}</CardTitle>}
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Available</CardDescription>
            {wallet.isPending ? <Skeleton className="h-7 w-24" /> : <CardTitle className="text-2xl tabular-nums">{formatMoney(wallet.data?.available_balance, currency)}</CardTitle>}
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Reserved (in-flight)</CardDescription>
            {wallet.isPending ? <Skeleton className="h-7 w-24" /> : <CardTitle className="text-2xl tabular-nums">{formatMoney(wallet.data?.reserved_balance, currency)}</CardTitle>}
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Lifetime credited / debited</CardDescription>
            {wallet.isPending ? (
              <Skeleton className="h-7 w-32" />
            ) : (
              <CardTitle className="text-lg tabular-nums">
                {formatMoney(wallet.data?.total_credited, currency)} / {formatMoney(wallet.data?.total_debited, currency)}
              </CardTitle>
            )}
          </CardHeader>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Plus className="h-4 w-4" aria-hidden /> Top up wallet
          </CardTitle>
          <CardDescription>
            Razorpay hosted checkout (test mode). Your wallet is credited only by the verified webhook.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="w-full space-y-2 sm:max-w-[12rem]">
            <Label htmlFor="topup-amount">Amount ({currency})</Label>
            <Input
              id="topup-amount"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
            />
          </div>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Quick amounts">
            {PRESET_AMOUNTS.map((preset) => (
              <Button
                key={preset}
                type="button"
                variant={amount === preset ? "default" : "outline"}
                size="sm"
                aria-pressed={amount === preset}
                onClick={() => setAmount(preset)}
              >
                {formatMoney(preset, currency)}
              </Button>
            ))}
          </div>
          <Button onClick={startTopup} disabled={createTopup.isPending}>
            <CreditCard className="h-4 w-4" /> {createTopup.isPending ? "Creating order…" : "Pay with Razorpay"}
          </Button>
          {paymentsUnconfigured && (
            <p className="text-xs text-muted-foreground sm:max-w-xs">
              Payments not configured: the server has no Razorpay keys yet, so top-ups are unavailable.
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Payment history</CardTitle>
          <CardDescription>Top-up orders and their provider status.</CardDescription>
        </CardHeader>
        <CardContent>
          {topups.isPending ? (
            <Skeleton className="h-20 w-full" />
          ) : topups.isError ? (
            <ErrorState message="Could not load payment history." onRetry={() => topups.refetch()} />
          ) : (topups.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No top-ups yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Receipt</th>
                    <th className="py-2 pr-4 font-medium">Amount</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 font-medium">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {topups.data?.map((order) => (
                    <tr key={order.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 font-mono text-xs">{order.receipt}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(order.amount, order.currency)}</td>
                      <td className="py-2 pr-4">
                        <Badge variant={order.status === "paid" ? "success" : order.status === "failed" ? "destructive" : "secondary"}>
                          {order.status}
                        </Badge>
                      </td>
                      <td className="py-2 text-xs text-muted-foreground">{new Date(order.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <div>
            <CardTitle className="text-base">Wallet ledger</CardTitle>
            <CardDescription>Immutable entries, newest first.</CardDescription>
          </div>
          <select
            aria-label="Filter by transaction type"
            className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
            value={ledgerType}
            onChange={(event) => setLedgerType(event.target.value as (typeof LEDGER_TYPES)[number])}
          >
            {LEDGER_TYPES.map((type) => (
              <option key={type} value={type}>
                {type === "all" ? "All types" : type}
              </option>
            ))}
          </select>
        </CardHeader>
        <CardContent className="space-y-3">
          {ledger.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : ledger.isError ? (
            <ErrorState message="Could not load the ledger." onRetry={() => ledger.refetch()} />
          ) : filteredLedger.length === 0 ? (
            <p className="text-sm text-muted-foreground">No ledger entries on this page.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Type</th>
                    <th className="py-2 pr-4 font-medium">Amount</th>
                    <th className="hidden py-2 pr-4 font-medium sm:table-cell">Balance after</th>
                    <th className="hidden py-2 pr-4 font-medium md:table-cell">Reference</th>
                    <th className="py-2 font-medium">Date</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredLedger.map((entry) => (
                    <tr key={entry.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 capitalize">{entry.transaction_type}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(entry.amount, currency)}</td>
                      <td className="hidden py-2 pr-4 tabular-nums sm:table-cell">{formatMoney(entry.balance_after, currency)}</td>
                      <td className="hidden max-w-[16rem] truncate py-2 pr-4 text-xs text-muted-foreground md:table-cell">{entry.reference_id ?? entry.description ?? "—"}</td>
                      <td className="py-2 text-xs text-muted-foreground">{new Date(entry.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Page offset {ledgerOffset} · {ledger.data?.data.length ?? 0} rows</span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={ledgerOffset === 0} onClick={() => setLedgerOffset(Math.max(0, ledgerOffset - 100))}>
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={(ledger.data?.data.length ?? 0) < 100}
                onClick={() => setLedgerOffset(ledgerOffset + 100)}
              >
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <WalletIcon className="h-4 w-4" aria-hidden /> Active reservations
          </CardTitle>
          <CardDescription>Holds for in-flight requests (latest 50).</CardDescription>
        </CardHeader>
        <CardContent>
          {reservations.isPending ? (
            <Skeleton className="h-16 w-full" />
          ) : reservations.isError ? (
            <ErrorState message="Could not load reservations." onRetry={() => reservations.refetch()} />
          ) : (reservations.data?.data.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No reservations.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Amount</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 pr-4 font-medium">Reference</th>
                    <th className="py-2 font-medium">Date</th>
                  </tr>
                </thead>
                <tbody>
                  {reservations.data?.data.map((entry) => (
                    <tr key={entry.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(entry.amount, currency)}</td>
                      <td className="py-2 pr-4">
                        <Badge variant="secondary">{entry.status}</Badge>
                      </td>
                      <td className="max-w-[16rem] truncate py-2 pr-4 font-mono text-xs">{entry.reference_id ?? "—"}</td>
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
