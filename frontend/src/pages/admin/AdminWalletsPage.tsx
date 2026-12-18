import { AlertCircle, Minus, Plus, RefreshCw, Wallet as WalletIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import {
  useAdjustWallet,
  useAdminWallet,
  useAdminWalletTransactions,
  useAdminWallets,
  useCreditWallet,
} from "@/hooks/admin";
import { formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 20;

export function AdminWalletsPage() {
  const [offset, setOffset] = useState(0);
  const wallets = useAdminWallets(PAGE_SIZE, offset);
  const [selected, setSelected] = useState<{ id: string } | null>(null);
  const wallet = useAdminWallet(selected?.id ?? null);
  const transactions = useAdminWalletTransactions(selected?.id ?? null, 10, 0);
  const credit = useCreditWallet(selected?.id ?? null);
  const adjust = useAdjustWallet(selected?.id ?? null);

  const [mode, setMode] = useState<"credit" | "adjust">("credit");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [operationId, setOperationId] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  const currency = wallet.data?.currency ?? "INR";

  const resetForm = () => {
    setAmount("");
    setReason("");
    setOperationId("");
    setConfirmed(false);
  };

  const submit = async () => {
    if (!amount || !reason.trim() || !operationId.trim()) {
      toast.error("Amount, reason and operation id are required");
      return;
    }
    if (!confirmed) {
      toast.error("Tick the confirmation box first");
      return;
    }
    try {
      if (mode === "credit") {
        await credit.mutateAsync({ amount, reason: reason.trim(), operation_id: operationId.trim() });
        toast.success("Wallet credited");
      } else {
        await adjust.mutateAsync({ amount, reason: reason.trim(), operation_id: operationId.trim() });
        toast.success("Wallet adjusted");
      }
      resetForm();
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, {
        description: mapped.requestId ? `${mapped.message} (request ${mapped.requestId})` : mapped.message,
      });
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Wallets</h1>
        <p className="text-sm text-muted-foreground">Inspect balances and perform audited manual operations.</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <WalletIcon className="h-4 w-4" aria-hidden /> Tenant wallets
          </CardTitle>
          <CardDescription>Click a wallet to open it. Every manual operation is written to the ledger.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {wallets.isPending ? (
            <Skeleton className="h-40 w-full" />
          ) : wallets.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load wallets.
              </span>
              <Button variant="outline" size="sm" onClick={() => wallets.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (wallets.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No wallets.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Workspace</th>
                    <th className="py-2 pr-4 font-medium">Balance</th>
                    <th className="py-2 pr-4 font-medium">Reserved</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 font-medium">Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {wallets.data?.map((entry) => (
                    <tr
                      key={entry.id}
                      className="cursor-pointer border-b last:border-0 hover:bg-muted/50"
                      onClick={() => {
                        setSelected({ id: entry.tenant_id });
                        resetForm();
                      }}
                    >
                      <td className="py-2 pr-4">
                        <div className="font-medium">{entry.tenant_name ?? "Unnamed workspace"}</div>
                        <div className="font-mono text-xs text-muted-foreground">{entry.tenant_id.slice(0, 8)}…</div>
                      </td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(entry.balance, entry.currency)}</td>
                      <td className="py-2 pr-4 tabular-nums">{formatMoney(entry.reserved_balance, entry.currency)}</td>
                      <td className="py-2 pr-4">
                        <Badge variant={entry.status === "active" ? "success" : "secondary"}>{entry.status}</Badge>
                      </td>
                      <td className="py-2 text-xs text-muted-foreground">{new Date(entry.updated_at).toLocaleString()}</td>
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
              <Button variant="outline" size="sm" disabled={(wallets.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <Dialog open={selected !== null} onOpenChange={(isOpen) => !isOpen && setSelected(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Wallet {selected?.id.slice(0, 8)}…</DialogTitle>
            <DialogDescription>Manual operations are permanent ledger entries.</DialogDescription>
          </DialogHeader>

          {wallet.isPending ? (
            <Skeleton className="h-20 w-full" />
          ) : wallet.isError ? (
            <p className="text-sm text-destructive">Could not load this wallet.</p>
          ) : (
            <div className="grid grid-cols-2 gap-3 rounded-md border p-3 text-sm sm:grid-cols-4">
              <div>
                <p className="text-xs text-muted-foreground">Balance</p>
                <p className="font-semibold tabular-nums">{formatMoney(wallet.data?.balance, currency)}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Available</p>
                <p className="font-semibold tabular-nums">{formatMoney(wallet.data?.available_balance, currency)}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Reserved</p>
                <p className="font-semibold tabular-nums">{formatMoney(wallet.data?.reserved_balance, currency)}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Status</p>
                <Badge variant="secondary">{wallet.data?.status}</Badge>
              </div>
            </div>
          )}

          <div className="flex gap-1 rounded-md border p-1">
            <Button variant={mode === "credit" ? "secondary" : "ghost"} size="sm" className="flex-1" onClick={() => setMode("credit")}>
              <Plus className="h-3.5 w-3.5" /> Credit
            </Button>
            <Button variant={mode === "adjust" ? "secondary" : "ghost"} size="sm" className="flex-1" onClick={() => setMode("adjust")}>
              <Minus className="h-3.5 w-3.5" /> Adjustment
            </Button>
          </div>

          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-2">
                <Label htmlFor="w-amount">Amount ({currency})</Label>
                <Input id="w-amount" inputMode="decimal" value={amount} onChange={(event) => setAmount(event.target.value)} />
              </div>
              <div className="space-y-2">
                <Label htmlFor="w-op">Operation id</Label>
                <Input id="w-op" placeholder="ui:credit:001" value={operationId} onChange={(event) => setOperationId(event.target.value)} />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="w-reason">Reason</Label>
              <Input id="w-reason" placeholder="Why is this change needed?" value={reason} onChange={(event) => setReason(event.target.value)} />
            </div>
            <label className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs">
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-primary" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
              I understand this writes to the real wallet ledger{mode === "adjust" ? " and may reduce the balance" : ""}.
            </label>
          </div>

          <div className="space-y-2">
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Recent entries</p>
            {transactions.isPending ? (
              <Skeleton className="h-16 w-full" />
            ) : (transactions.data?.data.length ?? 0) === 0 ? (
              <p className="text-xs text-muted-foreground">No entries.</p>
            ) : (
              <ul className="space-y-1 text-xs">
                {transactions.data?.data.map((entry) => (
                  <li key={entry.id} className="flex justify-between gap-2 border-b pb-1 last:border-0">
                    <span className="capitalize">{entry.transaction_type}</span>
                    <span className="tabular-nums">{formatMoney(entry.amount, currency)}</span>
                    <span className="text-muted-foreground">{new Date(entry.created_at).toLocaleDateString()}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => setSelected(null)}>Close</Button>
            <Button onClick={submit} disabled={credit.isPending || adjust.isPending}>
              {mode === "credit" ? "Credit wallet" : "Apply adjustment"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
