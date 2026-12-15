import { AlertCircle, Check, Copy, Plus, RefreshCw, Trash2, Webhook } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import {
  useCreateTenantWebhook,
  useDeleteTenantWebhook,
  useTenantWebhooks,
  type TenantWebhook,
  type TenantWebhookCreated,
} from "@/hooks/use-webhooks";
import { DateCell } from "@/components/DateCell";
import { PageHeader } from "@/components/PageHeader";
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

const EVENT_OPTIONS = [
  "wallet.credited",
  "wallet.low_balance",
  "api_key.revoked",
  "spend_cap.reached",
  "reconciliation.required",
] as const;

export function UserWebhooksPage() {
  const webhooks = useTenantWebhooks();
  const create = useCreateTenantWebhook();
  const remove = useDeleteTenantWebhook();
  const [createOpen, setCreateOpen] = useState(false);
  const [created, setCreated] = useState<TenantWebhookCreated | null>(null);
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>(["wallet.credited"]);
  const [copied, setCopied] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<TenantWebhook | null>(null);

  const submit = async () => {
    try {
      const result = await create.mutateAsync({ url: url.trim(), events });
      setCreateOpen(false);
      setUrl("");
      setEvents(["wallet.credited"]);
      setCreated(result);
      toast.success("Webhook endpoint created");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await remove.mutateAsync(deleteTarget.id);
      toast.success("Webhook endpoint disabled");
      setDeleteTarget(null);
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  const copySecret = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.secret);
      setCopied(true);
      toast.success("Secret copied");
    } catch {
      toast.error("Copy failed");
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Webhooks"
        description="Signed outgoing events for your tenant (HMAC, bounded retries)."
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" /> Add endpoint
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Webhook className="h-4 w-4" aria-hidden /> Endpoints
          </CardTitle>
          <CardDescription>Payloads are signed with each endpoint's secret.</CardDescription>
        </CardHeader>
        <CardContent>
          {webhooks.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : webhooks.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load webhooks.
              </span>
              <Button variant="outline" size="sm" onClick={() => webhooks.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (webhooks.data?.length ?? 0) === 0 ? (
            <div className="flex flex-col items-center gap-2 p-8 text-center">
              <Webhook className="h-8 w-8 text-muted-foreground" aria-hidden />
              <p className="font-medium">No webhook endpoints</p>
              <p className="text-sm text-muted-foreground">Add one to receive wallet and key events.</p>
              <Button size="sm" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" /> Add endpoint
              </Button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">URL</th>
                    <th className="py-2 pr-4 font-medium">Events</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="hidden py-2 pr-4 font-medium sm:table-cell">Created</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {webhooks.data?.map((endpoint) => (
                    <tr key={endpoint.id} className="border-b last:border-0">
                      <td className="max-w-[18rem] truncate py-2 pr-4 font-mono text-xs">{endpoint.url}</td>
                      <td className="py-2 pr-4">
                        <div className="flex flex-wrap gap-1">
                          {endpoint.events.map((event) => (
                            <Badge key={event} variant="secondary">
                              {event}
                            </Badge>
                          ))}
                        </div>
                      </td>
                      <td className="py-2 pr-4">
                        <Badge variant={endpoint.enabled ? "success" : "outline"}>
                          {endpoint.enabled ? "enabled" : "disabled"}
                        </Badge>
                      </td>
                      <td className="hidden py-2 pr-4 text-xs text-muted-foreground sm:table-cell">
                        <DateCell iso={endpoint.created_at} />
                      </td>
                      <td className="py-2 text-right">
                        <Button variant="ghost" size="sm" disabled={!endpoint.enabled} onClick={() => setDeleteTarget(endpoint)}>
                          <Trash2 className="h-3.5 w-3.5" /> Disable
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Create */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add webhook endpoint</DialogTitle>
            <DialogDescription>Must be an HTTPS URL you control. The signing secret is shown once.</DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="wh-url">Endpoint URL</Label>
              <Input id="wh-url" placeholder="https://example.com/hooks/gateway" value={url} onChange={(event) => setUrl(event.target.value)} />
            </div>
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Events</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {EVENT_OPTIONS.map((event) => (
                  <label key={event} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="h-4 w-4 accent-primary"
                      checked={events.includes(event)}
                      onChange={(changeEvent) =>
                        setEvents(
                          changeEvent.target.checked
                            ? [...events, event]
                            : events.filter((value) => value !== event),
                        )
                      }
                    />
                    {event}
                  </label>
                ))}
              </div>
            </fieldset>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button onClick={submit} disabled={!url.trim() || events.length === 0 || create.isPending}>
              {create.isPending ? "Creating…" : "Create endpoint"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Secret shown once */}
      <Dialog open={created !== null} onOpenChange={(open) => { if (!open) setCreated(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Check className="h-4 w-4 text-success" /> Endpoint created
            </DialogTitle>
            <DialogDescription>Copy the signing secret now; it is never shown again.</DialogDescription>
          </DialogHeader>
          <div className="flex gap-2">
            <Input readOnly value={created?.secret ?? ""} className="font-mono text-xs" aria-label="Webhook signing secret" />
            <Button variant="outline" size="icon" onClick={copySecret} aria-label="Copy secret">
              {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
            </Button>
          </div>
          <DialogFooter>
            <Button onClick={() => setCreated(null)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Disable confirm */}
      <Dialog open={deleteTarget !== null} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Disable this endpoint?</DialogTitle>
            <DialogDescription className="break-all">{deleteTarget?.url}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="destructive" onClick={confirmDelete} disabled={remove.isPending}>
              {remove.isPending ? "Disabling…" : "Disable endpoint"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
