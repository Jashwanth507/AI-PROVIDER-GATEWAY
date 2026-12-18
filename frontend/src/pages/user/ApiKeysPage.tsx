import { zodResolver } from "@hookform/resolvers/zod";
import {
  AlertCircle,
  Check,
  Copy,
  KeyRound,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { API_BASE_URL } from "@/api/client";
import { mapApiError } from "@/api/errors";
import {
  useApiKeys,
  useCreateApiKey,
  useRevokeApiKey,
  type ApiKeyCreatedResponse,
  type ApiKeyCreateRequest,
  type ApiKeyResponse,
} from "@/hooks/use-api-keys";
import { formatMoney } from "@/lib/money";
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
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const SCOPES = ["models:read", "gateway:invoke"] as const;

const schema = z.object({
  name: z.string().min(1, "Name is required").max(100),
  scopes: z.array(z.string()).min(1, "Select at least one scope"),
  expires_at: z.string().optional(),
  allowed_ips: z.string().optional(),
  daily_spend_cap: z.string().optional(),
  monthly_spend_cap: z.string().optional(),
});

type FormValues = z.infer<typeof schema>;

function parseIps(raw?: string): string[] | null {
  if (!raw) return null;
  const ips = raw
    .split(/[\s,;]+/)
    .map((value) => value.trim())
    .filter(Boolean);
  return ips.length ? ips : null;
}

function optionalAmount(raw?: string): string | null {
  const value = raw?.trim();
  if (!value) return null;
  return value;
}

function keyStatus(key: ApiKeyResponse): { label: string; variant: "default" | "secondary" | "destructive" | "outline" } {
  if (key.revoked_at) return { label: "Revoked", variant: "destructive" };
  if (key.expires_at && new Date(key.expires_at) <= new Date()) return { label: "Expired", variant: "outline" };
  if (!key.is_active) return { label: "Inactive", variant: "secondary" };
  return { label: "Active", variant: "default" };
}

export function ApiKeysPage() {
  const keys = useApiKeys();
  const createKey = useCreateApiKey();
  const revokeKey = useRevokeApiKey();
  const [createOpen, setCreateOpen] = useState(false);
  const [created, setCreated] = useState<ApiKeyCreatedResponse | null>(null);
  const [copied, setCopied] = useState(false);
  const [revokeTarget, setRevokeTarget] = useState<ApiKeyResponse | null>(null);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: "",
      scopes: [...SCOPES],
      expires_at: "",
      allowed_ips: "",
      daily_spend_cap: "",
      monthly_spend_cap: "",
    },
  });

  const onCreate = handleSubmit(async (values) => {
    const payload: ApiKeyCreateRequest = {
      name: values.name.trim(),
      scopes: values.scopes,
      expires_at: values.expires_at ? new Date(values.expires_at).toISOString() : null,
      allowed_ips: parseIps(values.allowed_ips),
      daily_spend_cap: optionalAmount(values.daily_spend_cap),
      monthly_spend_cap: optionalAmount(values.monthly_spend_cap),
    };
    try {
      const result = await createKey.mutateAsync(payload);
      setCreateOpen(false);
      reset();
      setCopied(false);
      setCreated(result);
      toast.success("API key created");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, {
        description: mapped.requestId ? `${mapped.message} (request ${mapped.requestId})` : mapped.message,
      });
    }
  });

  const onRevoke = async () => {
    if (!revokeTarget) return;
    try {
      await revokeKey.mutateAsync(revokeTarget.id);
      toast.success("API key revoked");
      setRevokeTarget(null);
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  const copyKey = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.api_key);
      setCopied(true);
      toast.success("Copied to clipboard");
    } catch {
      toast.error("Copy failed", { description: "Select the key text and copy it manually." });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">API Keys</h1>
          <p className="text-sm text-muted-foreground">
            Keys are shown once and stored hashed. Set scopes, expiry, IP allowlists and spend caps.
          </p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus className="h-4 w-4" /> Create key
        </Button>
      </div>

      <Card>
        <CardContent className="p-0">
          {keys.isPending ? (
            <div className="space-y-3 p-6">
              <Skeleton className="h-6 w-full" />
              <Skeleton className="h-6 w-full" />
              <Skeleton className="h-6 w-2/3" />
            </div>
          ) : keys.isError ? (
            <div className="flex flex-col items-start gap-3 p-6 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load API keys.
              </span>
              <Button variant="outline" size="sm" onClick={() => keys.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (keys.data?.length ?? 0) === 0 ? (
            <div className="flex flex-col items-center gap-3 p-10 text-center">
              <KeyRound className="h-8 w-8 text-muted-foreground" aria-hidden />
              <div>
                <p className="font-medium">No API keys yet</p>
                <p className="text-sm text-muted-foreground">Create a key to call the gateway.</p>
              </div>
              <Button size="sm" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" /> Create key
              </Button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="p-4 font-medium">Name</th>
                    <th className="p-4 font-medium">Prefix</th>
                    <th className="hidden p-4 font-medium md:table-cell">Scopes</th>
                    <th className="hidden p-4 font-medium lg:table-cell">Caps (daily / monthly)</th>
                    <th className="hidden p-4 font-medium xl:table-cell">Allowed IPs</th>
                    <th className="hidden p-4 font-medium sm:table-cell">Expiry</th>
                    <th className="p-4 font-medium">Status</th>
                    <th className="p-4" />
                  </tr>
                </thead>
                <tbody>
                  {keys.data?.map((key) => {
                    const status = keyStatus(key);
                    return (
                      <tr key={key.id} className="border-b last:border-0">
                        <td className="p-4 font-medium">{key.name}</td>
                        <td className="p-4 font-mono text-xs text-muted-foreground">
                          aig_live_{key.key_prefix}…
                        </td>
                        <td className="hidden p-4 md:table-cell">
                          <div className="flex flex-wrap gap-1">
                            {key.scopes.map((scope) => (
                              <Badge key={scope} variant="secondary">
                                {scope}
                              </Badge>
                            ))}
                          </div>
                        </td>
                        <td className="hidden p-4 text-xs tabular-nums lg:table-cell">
                          {key.daily_spend_cap ? formatMoney(key.daily_spend_cap) : "∞"} /{" "}
                          {key.monthly_spend_cap ? formatMoney(key.monthly_spend_cap) : "∞"}
                        </td>
                        <td className="hidden p-4 text-xs text-muted-foreground xl:table-cell">
                          {key.allowed_ips?.length ? `${key.allowed_ips.length} entr${key.allowed_ips.length === 1 ? "y" : "ies"}` : "any"}
                        </td>
                        <td className="hidden p-4 text-xs text-muted-foreground sm:table-cell">
                          {key.expires_at ? new Date(key.expires_at).toLocaleString() : "never"}
                        </td>
                        <td className="p-4">
                          <Badge variant={status.variant}>{status.label}</Badge>
                        </td>
                        <td className="p-4 text-right">
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={Boolean(key.revoked_at)}
                            onClick={() => setRevokeTarget(key)}
                          >
                            <Trash2 className="h-3.5 w-3.5" /> Revoke
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Create dialog */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Create API key</DialogTitle>
            <DialogDescription>
              The secret is shown once after creation. Store it securely.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={onCreate} className="space-y-4" noValidate>
            <div className="space-y-2">
              <Label htmlFor="key-name">Name</Label>
              <Input id="key-name" placeholder="local-dev" {...register("name")} />
              {errors.name && <p className="text-xs text-destructive">{errors.name.message}</p>}
            </div>
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Scopes</legend>
              <div className="flex flex-wrap gap-4">
                {SCOPES.map((scope) => (
                  <label key={scope} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" value={scope} className="h-4 w-4 accent-primary" {...register("scopes")} />
                    {scope}
                  </label>
                ))}
              </div>
              {errors.scopes && <p className="text-xs text-destructive">{errors.scopes.message}</p>}
            </fieldset>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="key-expiry">Expiry (optional)</Label>
                <Input id="key-expiry" type="datetime-local" {...register("expires_at")} />
              </div>
              <div className="space-y-2">
                <Label htmlFor="key-ips">IP allowlist (optional)</Label>
                <Input id="key-ips" placeholder="203.0.113.0/24, 198.51.100.7" {...register("allowed_ips")} />
              </div>
              <div className="space-y-2">
                <Label htmlFor="key-daily">Daily spend cap (INR)</Label>
                <Input id="key-daily" inputMode="decimal" placeholder="e.g. 100" {...register("daily_spend_cap")} />
              </div>
              <div className="space-y-2">
                <Label htmlFor="key-monthly">Monthly spend cap (INR)</Label>
                <Input id="key-monthly" inputMode="decimal" placeholder="e.g. 1000" {...register("monthly_spend_cap")} />
              </div>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={createKey.isPending}>
                {createKey.isPending ? "Creating…" : "Create key"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Show-once dialog */}
      <Dialog open={created !== null} onOpenChange={(open) => { if (!open) setCreated(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Check className="h-4 w-4 text-success" /> Key created
            </DialogTitle>
            <DialogDescription>
              Copy it now. It will never be shown again.
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-start gap-2 rounded-md border bg-muted/40 p-3 text-xs text-warning">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            Store this key in a password manager or secret store. Anyone with it can call the gateway
            within its scopes and limits.
          </div>
          <div className="flex gap-2">
            <Input readOnly value={created?.api_key ?? ""} className="font-mono text-xs" aria-label="New API key" />
            <Button type="button" variant="outline" size="icon" onClick={copyKey} aria-label="Copy API key">
              {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
            </Button>
          </div>
          <div className="space-y-1.5">
            <p className="text-xs font-medium text-muted-foreground">Quick start</p>
            <pre
              data-testid="key-quickstart"
              className="overflow-x-auto rounded-md border bg-muted/40 p-3 font-mono text-[11px] leading-relaxed"
            >{`export GATEWAY_API_KEY="<paste the key above>"
curl ${API_BASE_URL || window.location.origin}/v1/chat/completions \\
  -H "Authorization: Bearer $GATEWAY_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"model": "<model id from the Models page>", "messages": [{"role": "user", "content": "Hello"}]}'`}</pre>
          </div>
          <DialogFooter>
            <Button onClick={() => setCreated(null)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Revoke confirm */}
      <Dialog open={revokeTarget !== null} onOpenChange={(open) => { if (!open) setRevokeTarget(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Revoke “{revokeTarget?.name}”?</DialogTitle>
            <DialogDescription>
              Requests using this key will start failing immediately. This cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRevokeTarget(null)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={onRevoke} disabled={revokeKey.isPending}>
              {revokeKey.isPending ? "Revoking…" : "Revoke key"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
