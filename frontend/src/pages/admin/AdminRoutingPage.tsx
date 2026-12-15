import { AlertCircle, ArrowDown, ArrowUp, RefreshCw, Route, Save, Zap } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import { useRoutingConfig, useUpdateRouting } from "@/hooks/admin-management";
import { moveItem, previewProviderId } from "@/lib/routing";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

const STRATEGIES = [
  { value: "priority", label: "Priority", hint: "Lowest priority number first; no fallback chain." },
  { value: "cheapest", label: "Cheapest", hint: "Lowest active price first; unpriced providers excluded." },
  { value: "fallback", label: "Fallback", hint: "Priority order with fallback to the next provider on retryable failures." },
] as const;

export function AdminRoutingPage() {
  const config = useRoutingConfig();
  const update = useUpdateRouting();
  const [strategy, setStrategy] = useState("priority");
  const [enabled, setEnabled] = useState(true);
  const [orders, setOrders] = useState<Record<string, string[]>>({});

  useEffect(() => {
    if (config.data) {
      setStrategy(config.data.default_strategy);
      setEnabled(config.data.enabled);
      setOrders(
        Object.fromEntries(config.data.models.map((model) => [model.model_name, model.provider_order])),
      );
    }
  }, [config.data]);

  const dirty = useMemo(() => {
    if (!config.data) return false;
    return (
      strategy !== config.data.default_strategy ||
      enabled !== config.data.enabled ||
      config.data.models.some(
        (model) => JSON.stringify(model.provider_order) !== JSON.stringify(orders[model.model_name] ?? []),
      )
    );
  }, [config.data, strategy, enabled, orders]);

  const save = async () => {
    try {
      await update.mutateAsync({
        default_strategy: strategy as "priority" | "cheapest" | "fallback",
        enabled,
        provider_order: orders,
      });
      toast.success("Routing configuration saved");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Routing"
        description="Default strategy and per-model provider order. The preview reflects what the routing engine will pick."
        crumbs={[{ label: "Admin", to: "/admin" }, { label: "Routing" }]}
        actions={
          <Button onClick={save} disabled={!dirty || update.isPending}>
            <Save className="h-4 w-4" /> {update.isPending ? "Saving…" : dirty ? "Save changes" : "Saved"}
          </Button>
        }
      />

      {config.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : config.isError ? (
        <Card>
          <CardContent className="flex flex-col items-start gap-2 p-6 text-sm text-destructive">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4" aria-hidden /> Could not load routing configuration.
            </span>
            <Button variant="outline" size="sm" onClick={() => config.refetch()}>
              <RefreshCw className="h-3 w-3" /> Retry
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Default strategy</CardTitle>
              <CardDescription>Applies to models without an explicit routing rule.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {STRATEGIES.map((option) => (
                  <button
                    key={option.value}
                    onClick={() => setStrategy(option.value)}
                    className={`rounded-md border px-3 py-2 text-left text-sm transition-colors ${
                      strategy === option.value ? "border-primary bg-secondary" : "hover:bg-accent"
                    }`}
                    aria-pressed={strategy === option.value}
                  >
                    <span className="block font-medium">{option.label}</span>
                    <span className="block text-xs text-muted-foreground">{option.hint}</span>
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-primary"
                  checked={enabled}
                  onChange={(event) => setEnabled(event.target.checked)}
                />
                Routing configuration enabled (overrides priority with the order below)
              </label>
            </CardContent>
          </Card>

          {(config.data?.models.length ?? 0) === 0 ? (
            <Card>
              <CardContent className="flex flex-col items-center gap-2 p-10 text-center">
                <Route className="h-8 w-8 text-muted-foreground" aria-hidden />
                <p className="font-medium">No models in the catalogue</p>
                <p className="text-sm text-muted-foreground">Add models first, then configure provider order.</p>
              </CardContent>
            </Card>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {config.data?.models.map((model) => {
                const order = orders[model.model_name] ?? [];
                const preview = previewProviderId(model.providers, order);
                const previewName = model.providers.find((entry) => entry.provider_id === preview)?.provider_name;
                return (
                  <Card key={model.model_name}>
                    <CardHeader className="pb-2">
                      <CardTitle className="flex items-center justify-between gap-2 text-base">
                        <span className="truncate font-mono text-sm">{model.model_name}</span>
                        <Badge variant={preview ? "success" : "warning"} className="shrink-0 gap-1">
                          <Zap className="h-3 w-3" aria-hidden />
                          {previewName ? `picks ${previewName}` : "nothing eligible"}
                        </Badge>
                      </CardTitle>
                      <CardDescription>Provider order (top = tried first)</CardDescription>
                    </CardHeader>
                    <CardContent className="space-y-2">
                      {order.map((providerId, index) => {
                        const provider = model.providers.find((entry) => entry.provider_id === providerId);
                        return (
                          <div
                            key={providerId}
                            className="flex items-center justify-between gap-2 rounded-md border px-2 py-1.5 text-sm"
                          >
                            <span className="flex min-w-0 items-center gap-2">
                              <span className="w-5 text-xs text-muted-foreground">{index + 1}.</span>
                              <span className="truncate">{provider?.provider_name ?? providerId}</span>
                              <Badge variant={provider?.preview_eligible ? "success" : "outline"} className="shrink-0">
                                {provider?.provider_status ?? "unknown"}
                              </Badge>
                              {provider && !provider.model_active && (
                                <Badge variant="warning" className="shrink-0">
                                  model off
                                </Badge>
                              )}
                            </span>
                            <span className="flex shrink-0 gap-1">
                              <Button
                                variant="ghost"
                                size="icon"
                                className="h-7 w-7"
                                disabled={index === 0}
                                aria-label={`Move ${provider?.provider_name ?? providerId} up`}
                                onClick={() =>
                                  setOrders({ ...orders, [model.model_name]: moveItem(order, index, -1) })
                                }
                              >
                                <ArrowUp className="h-3.5 w-3.5" />
                              </Button>
                              <Button
                                variant="ghost"
                                size="icon"
                                className="h-7 w-7"
                                disabled={index === order.length - 1}
                                aria-label={`Move ${provider?.provider_name ?? providerId} down`}
                                onClick={() =>
                                  setOrders({ ...orders, [model.model_name]: moveItem(order, index, 1) })
                                }
                              >
                                <ArrowDown className="h-3.5 w-3.5" />
                              </Button>
                            </span>
                          </div>
                        );
                      })}
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
