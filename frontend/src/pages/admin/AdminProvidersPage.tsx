import { AlertCircle, RefreshCw, Server } from "lucide-react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import { useAdminProviders, useSyncProviders, useUpdateProvider } from "@/hooks/admin";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export function AdminProvidersPage() {
  const providers = useAdminProviders();
  const sync = useSyncProviders();
  const updateProvider = useUpdateProvider();

  const toggleProvider = async (providerId: string, status: "active" | "disabled") => {
    try {
      await updateProvider.mutateAsync({ providerId, status });
      toast.success(status === "disabled" ? "Provider disabled" : "Provider enabled");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  const onSync = async () => {
    try {
      const result = (await sync.mutateAsync()) as {
        results?: { provider: string; status: string; models_seen?: number; created?: number; message?: string | null }[];
      };
      const lines = (result.results ?? []).map((r) =>
        r.status === "synced"
          ? `${r.provider}: ${r.models_seen ?? 0} models (${r.created ?? 0} new)${r.message ? ` · ${r.message}` : ""}`
          : `${r.provider}: ${r.status}${r.message ? ` (${r.message})` : ""}`,
      );
      toast.success("Provider sync finished", { description: lines.join("\n") || "No providers to sync." });
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Providers</h1>
          <p className="text-sm text-muted-foreground">
            Provider records and catalogue sync. Provider enable/disable is not exposed by the API yet.
          </p>
        </div>
        <Button onClick={onSync} disabled={sync.isPending}>
          <RefreshCw className={`h-4 w-4 ${sync.isPending ? "animate-spin" : ""}`} />
          {sync.isPending ? "Syncing…" : "Sync catalogue"}
        </Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Server className="h-4 w-4" aria-hidden /> Configured providers
          </CardTitle>
          <CardDescription>Sync pulls the provider's model list without re-enabling disabled models.</CardDescription>
        </CardHeader>
        <CardContent>
          {providers.isPending ? (
            <Skeleton className="h-32 w-full" />
          ) : providers.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load providers.
              </span>
              <Button variant="outline" size="sm" onClick={() => providers.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (providers.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No providers registered.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Name</th>
                    <th className="py-2 pr-4 font-medium">Type</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 pr-4 font-medium">Priority</th>
                    <th className="py-2 pr-4 font-medium">Mock</th>
                    <th className="py-2 pr-4 font-medium">Last synced</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {providers.data?.map((provider) => (
                    <tr key={provider.id} className="border-b last:border-0">
                      <td className="py-2 pr-4 font-medium">{provider.name}</td>
                      <td className="py-2 pr-4 text-xs">{provider.provider_type}</td>
                      <td className="py-2 pr-4">
                        <Badge variant={provider.status === "active" ? "success" : "secondary"}>{provider.status}</Badge>
                      </td>
                      <td className="py-2 pr-4 tabular-nums">{provider.priority}</td>
                      <td className="py-2 pr-4">{provider.is_mock ? <Badge variant="warning">mock</Badge> : <Badge variant="outline">live</Badge>}</td>
                      <td className="py-2 pr-4 text-xs text-muted-foreground">
                        {provider.last_synced_at ? new Date(provider.last_synced_at).toLocaleString() : "never"}
                      </td>
                      <td className="py-2 text-right">
                        <Button
                          variant={provider.status === "active" ? "outline" : "secondary"}
                          size="sm"
                          onClick={() => toggleProvider(provider.id, provider.status === "active" ? "disabled" : "active")}
                          disabled={updateProvider.isPending}
                        >
                          {provider.status === "active" ? "Disable" : "Enable"}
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
    </div>
  );
}
