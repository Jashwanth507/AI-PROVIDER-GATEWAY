import { AlertCircle, Boxes, Check, Copy, Radio, RefreshCw, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { useModels } from "@/hooks/use-models";
import { formatCount } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const KNOWN_CAPABILITIES = [
  "chat",
  "streaming",
  "tool_calling",
  "vision",
  "reasoning",
  "prompt_caching",
  "token_counting",
];

/** Prices are per 1M tokens as decimal strings: show them exactly. */
function formatUnitPrice(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const trimmed = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return `₹${trimmed || "0"}`;
}

function isPriced(model: { input_price?: number | string | null; output_price?: number | string | null }): boolean {
  return model.input_price != null && model.output_price != null;
}

function CopyModelId({ id }: { id: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="h-7 w-7 shrink-0"
      aria-label={`Copy model id ${id}`}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(id);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        } catch {
          toast.error("Could not copy. Select the id and copy it manually.");
        }
      }}
    >
      {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
    </Button>
  );
}

export function ModelsPage() {
  const [search, setSearch] = useState("");
  const [capability, setCapability] = useState("");
  const [streamingOnly, setStreamingOnly] = useState(false);

  const models = useModels({
    capability: capability || undefined,
    streaming: streamingOnly || undefined,
  });

  const capabilities = useMemo(() => {
    const found = new Set(KNOWN_CAPABILITIES);
    for (const model of models.data?.data ?? []) {
      for (const value of model.capabilities ?? []) found.add(value);
    }
    return [...found].sort();
  }, [models.data]);

  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    const rows = (models.data?.data ?? []).filter(
      (model) =>
        !needle ||
        [model.display_name, model.model_name, model.public_model_id, model.provider_name]
          .filter(Boolean)
          .some((value) => String(value).toLowerCase().includes(needle)),
    );
    // Models you can call right now first; unpriced ones are rejected by the gateway.
    return [...rows].sort((a, b) => Number(isPriced(b)) - Number(isPriced(a)));
  }, [models.data, search]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Models</h1>
        <p className="text-sm text-muted-foreground">
          Catalogue of models available through the gateway, with capabilities, streaming support and
          prices per million tokens.
        </p>
      </div>

      <Card>
        <CardContent className="flex flex-col gap-4 p-4 md:flex-row md:items-end">
          <div className="flex-1 space-y-2">
            <Label htmlFor="model-search">Search</Label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
              <Input
                id="model-search"
                className="pl-8"
                placeholder="Filter by name or provider"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
          </div>
          <div className="space-y-2 md:w-48">
            <Label htmlFor="model-capability">Capability</Label>
            <select
              id="model-capability"
              className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
              value={capability}
              onChange={(event) => setCapability(event.target.value)}
            >
              <option value="">All capabilities</option>
              {capabilities.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
          <label className="flex h-9 items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="h-4 w-4 accent-primary"
              checked={streamingOnly}
              onChange={(event) => setStreamingOnly(event.target.checked)}
            />
            Streaming only
          </label>
        </CardContent>
      </Card>

      {models.isPending ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2, 3, 4, 5].map((index) => (
            <Skeleton key={index} className="h-40 w-full" />
          ))}
        </div>
      ) : models.isError ? (
        <Card>
          <CardContent className="flex flex-col items-start gap-3 p-6 text-sm text-destructive">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4" aria-hidden /> Could not load the model catalogue.
            </span>
            <Button variant="outline" size="sm" onClick={() => models.refetch()}>
              <RefreshCw className="h-3 w-3" /> Retry
            </Button>
          </CardContent>
        </Card>
      ) : filtered.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-2 p-10 text-center">
            <Boxes className="h-8 w-8 text-muted-foreground" aria-hidden />
            <p className="font-medium">No models match</p>
            <p className="text-sm text-muted-foreground">
              Adjust the filters, or ask an admin to sync the catalogue.
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((model) => (
            <Card key={model.id}>
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <CardTitle className="truncate text-base">{model.display_name}</CardTitle>
                    <div className="flex min-w-0 items-center gap-1">
                      <CardDescription className="truncate font-mono text-xs">
                        {model.public_model_id ?? model.model_name}
                      </CardDescription>
                      <CopyModelId id={model.public_model_id ?? model.model_name} />
                    </div>
                  </div>
                  {model.supports_streaming && (
                    <Badge variant="secondary" className="shrink-0 gap-1">
                      <Radio className="h-3 w-3" aria-hidden /> stream
                    </Badge>
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="outline">{model.provider_name}</Badge>
                  {model.provider_type === "top_billing" && (
                    <Badge variant="secondary">Powered by Top Billing</Badge>
                  )}
                  {model.provider_is_mock && <Badge variant="warning">mock</Badge>}
                  {!isPriced(model) && <Badge variant="outline">not available yet</Badge>}
                  {(model.capabilities ?? []).map((value) => (
                    <Badge key={value} variant="secondary">
                      {value}
                    </Badge>
                  ))}
                </div>
                {model.description && (
                  <p className="line-clamp-2 text-xs text-muted-foreground">{model.description}</p>
                )}
                <dl className="grid grid-cols-3 gap-2 border-t pt-3 text-xs">
                  <div>
                    <dt className="text-muted-foreground">Input / 1M</dt>
                    <dd className="font-medium tabular-nums">{formatUnitPrice(model.input_price)}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Output / 1M</dt>
                    <dd className="font-medium tabular-nums">{formatUnitPrice(model.output_price)}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Context</dt>
                    <dd className="font-medium tabular-nums">{formatCount(model.context_window)}</dd>
                  </div>
                </dl>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
