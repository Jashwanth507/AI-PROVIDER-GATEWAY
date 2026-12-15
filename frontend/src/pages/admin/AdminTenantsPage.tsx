import { AlertCircle, Building2, PauseCircle, PlayCircle, RefreshCw, Search } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import {
  useAdminTenantDetail,
  useAdminTenants,
  useUpdateTenantStatus,
  type AdminTenant,
} from "@/hooks/admin-management";
import { formatMoney } from "@/lib/money";
import { DateCell } from "@/components/DateCell";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

const PAGE_SIZE = 25;

export function AdminTenantsPage() {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const tenants = useAdminTenants(search, PAGE_SIZE, offset);
  const [selected, setSelected] = useState<AdminTenant | null>(null);
  const detail = useAdminTenantDetail(selected?.id ?? null);
  const updateStatus = useUpdateTenantStatus();
  const [confirmAction, setConfirmAction] = useState<"suspend" | "activate" | null>(null);

  const applyStatus = async () => {
    if (!selected || !confirmAction) return;
    try {
      await updateStatus.mutateAsync({
        tenantId: selected.id,
        status: confirmAction === "suspend" ? "suspended" : "active",
      });
      toast.success(confirmAction === "suspend" ? "Tenant suspended" : "Tenant activated");
      setConfirmAction(null);
      setSelected((current) =>
        current
          ? { ...current, status: confirmAction === "suspend" ? "suspended" : "active" }
          : current,
      );
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Tenants"
        description="Billing scopes, wallets, keys and usage per tenant."
        crumbs={[{ label: "Admin", to: "/admin" }, { label: "Tenants" }]}
      />

      <Card>
        <CardContent className="space-y-4 p-4">
          <div className="relative max-w-sm">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
            <Input
              className="pl-8"
              placeholder="Search name or slug"
              aria-label="Search tenants"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setOffset(0);
              }}
            />
          </div>

          {tenants.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : tenants.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load tenants.
              </span>
              <Button variant="outline" size="sm" onClick={() => tenants.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (tenants.data?.length ?? 0) === 0 ? (
            <div className="flex flex-col items-center gap-2 p-8 text-center">
              <Building2 className="h-8 w-8 text-muted-foreground" aria-hidden />
              <p className="font-medium">No tenants found</p>
              <p className="text-sm text-muted-foreground">Tenants are created on registration.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Tenant</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="hidden py-2 pr-4 font-medium sm:table-cell">Created</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {tenants.data?.map((tenant) => (
                    <tr key={tenant.id} className="border-b last:border-0">
                      <td className="py-2 pr-4">
                        <div className="font-medium">{tenant.name}</div>
                        <div className="font-mono text-xs text-muted-foreground">{tenant.slug}</div>
                      </td>
                      <td className="py-2 pr-4">
                        <Badge
                          variant={
                            tenant.status === "active" ? "success" : tenant.status === "suspended" ? "warning" : "outline"
                          }
                        >
                          {tenant.status}
                        </Badge>
                      </td>
                      <td className="hidden py-2 pr-4 text-xs text-muted-foreground sm:table-cell">
                        <DateCell iso={tenant.created_at} />
                      </td>
                      <td className="py-2 text-right">
                        <Button variant="outline" size="sm" onClick={() => setSelected(tenant)}>
                          View
                        </Button>
                      </td>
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
              <Button variant="outline" size="sm" disabled={(tenants.data?.length ?? 0) < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Detail drawer */}
      <Dialog open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{selected?.name}</DialogTitle>
            <DialogDescription>
              <span className="font-mono">{selected?.slug}</span> · tenant {selected?.id.slice(0, 8)}…
            </DialogDescription>
          </DialogHeader>

          {detail.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </div>
          ) : detail.isError ? (
            <p className="text-sm text-destructive">Could not load tenant details.</p>
          ) : detail.data ? (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 rounded-md border p-3 text-sm sm:grid-cols-4">
                <div>
                  <p className="text-xs text-muted-foreground">Wallet</p>
                  <p className="font-semibold tabular-nums">
                    {detail.data.wallet
                      ? formatMoney(detail.data.wallet.balance, detail.data.wallet.currency)
                      : "no wallet"}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Available</p>
                  <p className="font-semibold tabular-nums">
                    {detail.data.wallet
                      ? formatMoney(detail.data.wallet.available_balance, detail.data.wallet.currency)
                      : "—"}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Requests</p>
                  <p className="font-semibold tabular-nums">{detail.data.usage.total_requests}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Tokens</p>
                  <p className="font-semibold tabular-nums">{detail.data.usage.total_tokens}</p>
                </div>
              </div>

              <div>
                <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Charges by currency
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {detail.data.usage.developer_charges_by_currency.length === 0 ? (
                    <span className="text-sm text-muted-foreground">None yet.</span>
                  ) : (
                    detail.data.usage.developer_charges_by_currency.map((row) => (
                      <Badge key={row.currency} variant="secondary">
                        {formatMoney(row.total, row.currency)}
                      </Badge>
                    ))
                  )}
                </div>
              </div>

              <div>
                <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  API keys ({detail.data.api_keys.length})
                </p>
                {detail.data.api_keys.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No keys.</p>
                ) : (
                  <ul className="space-y-1 text-sm">
                    {detail.data.api_keys.map((key) => (
                      <li key={key.id} className="flex items-center justify-between gap-2 border-b py-1 last:border-0">
                        <span className="truncate">{key.name}</span>
                        <span className="font-mono text-xs text-muted-foreground">aig_live_{key.key_prefix}…</span>
                        <Badge variant={key.is_active ? "success" : "outline"}>
                          {key.is_active ? "active" : "inactive"}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ) : null}

          <DialogFooter className="gap-2">
            <Button variant="outline" onClick={() => setSelected(null)}>
              Close
            </Button>
            {selected?.status === "active" ? (
              <Button variant="destructive" onClick={() => setConfirmAction("suspend")}>
                <PauseCircle className="h-4 w-4" /> Suspend tenant
              </Button>
            ) : (
              <Button onClick={() => setConfirmAction("activate")}>
                <PlayCircle className="h-4 w-4" /> Activate tenant
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Confirm */}
      <Dialog open={confirmAction !== null} onOpenChange={(open) => !open && setConfirmAction(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {confirmAction === "suspend" ? "Suspend" : "Activate"} “{selected?.name}”?
            </DialogTitle>
            <DialogDescription>
              {confirmAction === "suspend"
                ? "All users and API keys of this tenant stop working immediately until it is reactivated."
                : "Users and API keys of this tenant will be able to use the gateway again."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmAction(null)}>
              Cancel
            </Button>
            <Button
              variant={confirmAction === "suspend" ? "destructive" : "default"}
              onClick={applyStatus}
              disabled={updateStatus.isPending}
            >
              {updateStatus.isPending ? "Applying…" : confirmAction === "suspend" ? "Suspend" : "Activate"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
