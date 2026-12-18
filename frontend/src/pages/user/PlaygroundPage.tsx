import {
  AlertTriangle,
  Check,
  ChevronDown,
  Copy,
  KeyRound,
  Play,
  Square,
  TerminalSquare,
  Timer,
  Zap,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { API_BASE_URL, apiRequest, generateRequestId } from "@/api/client";
import { useApiKey } from "@/auth/api-key-context";
import { ModelCombobox, type ModelPriceSummary } from "@/components/ModelCombobox";
import { usePublicPricing } from "@/hooks/use-public-catalogue";
import { useModels } from "@/hooks/use-models";
import { consumeGatewayStream, type GatewayApiKind, type StreamUsage } from "@/lib/gateway-stream";
import { formatCount, formatMoney } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

const APIS: { value: GatewayApiKind; label: string; path: string }[] = [
  { value: "chat", label: "Chat Completions", path: "/v1/chat/completions" },
  { value: "responses", label: "Responses", path: "/v1/responses" },
  { value: "messages", label: "Anthropic Messages", path: "/v1/messages" },
];

type SnippetLanguage = "curl" | "python" | "js";

interface RequestDetail {
  usage?: { input_tokens?: number; output_tokens?: number; total_tokens?: number } | null;
  request?: {
    developer_charge?: string | null;
    currency?: string | null;
    billing_status?: string | null;
    status_code?: number | null;
  } | null;
}

function buildBody(
  kind: GatewayApiKind,
  options: { model: string; system: string; user: string; temperature: number; maxTokens: number; stream: boolean },
): Record<string, unknown> {
  const messages = [
    ...(options.system.trim() ? [{ role: "system", content: options.system.trim() }] : []),
    { role: "user", content: options.user.trim() },
  ];
  if (kind === "chat") {
    return {
      model: options.model,
      messages,
      temperature: options.temperature,
      max_completion_tokens: options.maxTokens,
      stream: options.stream,
    };
  }
  if (kind === "responses") {
    return {
      model: options.model,
      input: options.user.trim(),
      ...(options.system.trim() ? { instructions: options.system.trim() } : {}),
      temperature: options.temperature,
      max_output_tokens: options.maxTokens,
      stream: options.stream,
    };
  }
  return {
    model: options.model,
    system: options.system.trim() || undefined,
    messages: [{ role: "user", content: options.user.trim() }],
    temperature: options.temperature,
    max_tokens: options.maxTokens,
    stream: options.stream,
  };
}

function extractText(kind: GatewayApiKind, payload: Record<string, unknown>): string {
  if (kind === "chat") {
    const choices = payload.choices as Array<{ message?: { content?: string } }> | undefined;
    return choices?.[0]?.message?.content ?? "";
  }
  if (kind === "responses") {
    if (typeof payload.output_text === "string") return payload.output_text;
    const output = payload.output as Array<{ content?: Array<{ text?: string }> }> | undefined;
    return (output ?? []).flatMap((item) => item.content ?? []).map((part) => part.text ?? "").join("");
  }
  const content = payload.content as Array<{ text?: string }> | undefined;
  return (content ?? []).map((block) => block.text ?? "").join("");
}

function buildSnippet(language: SnippetLanguage, path: string, body: Record<string, unknown>): string {
  const json = JSON.stringify(body, null, 2);
  if (language === "curl") {
    return `curl -s ${API_BASE_URL}${path} \\\n  -H "Authorization: Bearer $GATEWAY_API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '${json}'`;
  }
  if (language === "python") {
    return `import json, os\nimport requests\n\nresponse = requests.post(\n    "${API_BASE_URL}${path}",\n    headers={"Authorization": f"Bearer {os.environ['GATEWAY_API_KEY']}"},\n    json=${json.replace(/\btrue\b/g, "True").replace(/\bfalse\b/g, "False")},\n    stream=${String(body.stream ?? false).replace(/^./, (c) => c.toUpperCase())},\n)\nprint(response.json())`;
  }
  return `const response = await fetch("${API_BASE_URL}${path}", {\n  method: "POST",\n  headers: {\n    Authorization: \`Bearer \${process.env.GATEWAY_API_KEY}\`,\n    "Content-Type": "application/json",\n  },\n  body: JSON.stringify(${json}),\n});\nconsole.log(await response.json());`;
}

export function PlaygroundPage() {
  const models = useModels();
  const { apiKey, clearApiKey } = useApiKey();
  const [kind, setKind] = useState<GatewayApiKind>("chat");
  const [model, setModel] = useState("");
  const [system, setSystem] = useState("You are a concise assistant.");
  const [user, setUser] = useState("Explain what this gateway does in one sentence.");
  const [temperature, setTemperature] = useState(0.7);
  const [maxTokens, setMaxTokens] = useState(64);
  const [streaming, setStreaming] = useState(true);

  const [running, setRunning] = useState(false);
  const [output, setOutput] = useState("");
  const [rawJson, setRawJson] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [needsTopup, setNeedsTopup] = useState(false);
  const [warning, setWarning] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [ttftMs, setTtftMs] = useState<number | null>(null);
  const [elapsedMs, setElapsedMs] = useState<number | null>(null);
  const [usage, setUsage] = useState<StreamUsage | null>(null);
  const [detail, setDetail] = useState<RequestDetail | null>(null);
  const [snippetLanguage, setSnippetLanguage] = useState<SnippetLanguage>("curl");
  const [snippetOpen, setSnippetOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);

  const selected = useMemo(() => APIS.find((api) => api.value === kind)!, [kind]);
  const selectedModel = models.data?.data.find((entry) => entry.model_name === model || entry.public_model_id === model);
  const publicPricing = usePublicPricing();
  const modelPrices = useMemo(
    () =>
      Object.fromEntries(
        (publicPricing.data ?? []).map((row) => [
          row.model_id,
          {
            inputPerMillion: row.input_price_per_million,
            outputPerMillion: row.output_price_per_million,
            currency: row.currency,
          } satisfies ModelPriceSummary,
        ]),
      ),
    [publicPricing.data],
  );
  // Default to the first model that can actually be called (has a price).
  const pricingKnown = Object.keys(modelPrices).length > 0;
  const firstUsable =
    models.data?.data.find((entry) => !pricingKnown || modelPrices[entry.id]) ?? models.data?.data[0];
  const activeModel = model || firstUsable?.model_name || "";
  const snippet = useMemo(
    () =>
      buildSnippet(
        snippetLanguage,
        selected.path,
        buildBody(kind, { model: activeModel || "your-model", system, user, temperature, maxTokens, stream: streaming }),
      ),
    [snippetLanguage, selected.path, kind, activeModel, system, user, temperature, maxTokens, streaming],
  );

  const fetchDetail = async (id: string, key: string) => {
    try {
      const result = await apiRequest<RequestDetail>(`/v1/requests/${id}`, { token: key });
      setDetail(result);
    } catch {
      // Inspection is optional; the stream result is still shown.
    }
  };

  const run = async () => {
    setError(null);
    setNeedsTopup(false);
    setWarning(null);
    setOutput("");
    setRawJson("");
    setRequestId(null);
    setTtftMs(null);
    setElapsedMs(null);
    setUsage(null);
    setDetail(null);
    if (!apiKey) {
      toast.error("API key required", { description: "Create one under API Keys and connect it." });
      return;
    }
    const gatewayKey = apiKey;
    if (!activeModel) {
      toast.error("No model available", { description: "The catalogue is empty; sync models first." });
      return;
    }
    if (!user.trim()) {
      toast.error("Message required");
      return;
    }

    const controller = new AbortController();
    controllerRef.current = controller;
    setRunning(true);
    const started = performance.now();
    const firstTokenAt: { value: number | null } = { value: null };
    const body = buildBody(kind, { model: activeModel, system, user, temperature, maxTokens, stream: streaming });

    try {
      const response = await fetch(`${API_BASE_URL}${selected.path}`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${gatewayKey}`,
          "Content-Type": "application/json",
          "x-request-id": generateRequestId(),
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      const id = response.headers.get("x-request-id");
      if (id) setRequestId(id);

      if (!response.ok) {
        const text = await response.text();
        let message = `HTTP ${response.status}`;
        try {
          const parsed = JSON.parse(text) as { error?: { message?: string }; detail?: unknown };
          message = parsed.error?.message ?? (typeof parsed.detail === "string" ? parsed.detail : message);
        } catch {
          if (text) message = text.slice(0, 300);
        }
        if (response.status === 402) setNeedsTopup(true);
        throw new Error(message);
      }

      if (streaming && response.body) {
        const outcome = await consumeGatewayStream(kind, response.body, (delta) => {
          if (firstTokenAt.value === null) {
            firstTokenAt.value = performance.now() - started;
            setTtftMs(firstTokenAt.value);
          }
          setOutput((previous) => previous + delta);
        });
        setUsage(outcome.usage);
        if (outcome.errorMessage) setError(outcome.errorMessage);
        else if (!outcome.terminal) {
          setWarning("Stream ended before the terminal marker: partial output kept (billing finalized server-side).");
        }
      } else {
        const payload = (await response.json()) as Record<string, unknown>;
        setRawJson(JSON.stringify(payload, null, 2));
        setOutput(extractText(kind, payload));
        const payloadUsage = payload.usage as Record<string, number> | undefined;
        if (payloadUsage) {
          setUsage({
            inputTokens: payloadUsage.input_tokens ?? payloadUsage.prompt_tokens,
            outputTokens: payloadUsage.output_tokens ?? payloadUsage.completion_tokens,
            totalTokens: payloadUsage.total_tokens,
          });
        }
      }
      if (id) await fetchDetail(id, gatewayKey);
    } catch (caught) {
      if (caught instanceof DOMException && caught.name === "AbortError") {
        setWarning("Generation stopped by you. The backend finalized billing for the tokens already produced.");
      } else {
        setError(caught instanceof Error ? caught.message : "Request failed");
      }
    } finally {
      setElapsedMs(performance.now() - started);
      setRunning(false);
      controllerRef.current = null;
    }
  };

  const stop = () => controllerRef.current?.abort();

  const copySnippet = async () => {
    try {
      await navigator.clipboard.writeText(snippet);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
      toast.success("Snippet copied");
    } catch {
      toast.error("Copy failed");
    }
  };

  const charge = detail?.request?.developer_charge;
  const chargeCurrency = detail?.request?.currency ?? "INR";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Playground</h1>
        <p className="text-sm text-muted-foreground">
          Send real requests through the gateway and watch the stream token by token.
        </p>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <TerminalSquare className="h-4 w-4" aria-hidden /> Request
            </CardTitle>
            <CardDescription>The session key stays in this browser tab only and is cleared when you sign out.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between gap-2 rounded-md border bg-muted/40 px-3 py-2 text-xs">
              <span className="flex items-center gap-1.5">
                <KeyRound className="h-3.5 w-3.5" aria-hidden /> Session key connected (this tab only)
              </span>
              <Button variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={clearApiKey}>
                Disconnect
              </Button>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="pg-api">API</Label>
                <select
                  id="pg-api"
                  className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  value={kind}
                  onChange={(event) => setKind(event.target.value as GatewayApiKind)}
                >
                  {APIS.map((api) => (
                    <option key={api.value} value={api.value}>
                      {api.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                <Label>Model</Label>
                {models.isPending ? (
                  <Skeleton className="h-9 w-full" />
                ) : (
                  <ModelCombobox
                    models={models.data?.data ?? []}
                    prices={modelPrices}
                    value={activeModel}
                    onChange={setModel}
                  />
                )}
              </div>
            </div>

            {selectedModel && (
              <div className="flex flex-wrap items-center gap-1.5">
                {selectedModel.supports_streaming && <Badge variant="secondary">streaming</Badge>}
                {selectedModel.provider_type === "top_billing" && (
                  <Badge variant="outline">Powered by Top Billing</Badge>
                )}
                {(selectedModel.capabilities ?? []).map((capability) => (
                  <Badge key={capability} variant="outline">
                    {capability}
                  </Badge>
                ))}
                {selectedModel.provider_is_mock && <Badge variant="warning">mock provider</Badge>}
              </div>
            )}

            <div className="space-y-2">
              <Label htmlFor="pg-system">System message</Label>
              <textarea
                id="pg-system"
                rows={2}
                className="flex w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                value={system}
                onChange={(event) => setSystem(event.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="pg-user">User message</Label>
              <textarea
                id="pg-user"
                rows={4}
                className="flex w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                value={user}
                onChange={(event) => setUser(event.target.value)}
              />
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="pg-temp">Temperature ({temperature.toFixed(1)})</Label>
                <input
                  id="pg-temp"
                  type="range"
                  min={0}
                  max={2}
                  step={0.1}
                  className="w-full accent-primary"
                  value={temperature}
                  onChange={(event) => setTemperature(Number(event.target.value))}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="pg-max">Max tokens</Label>
                <Input
                  id="pg-max"
                  type="number"
                  min={1}
                  max={32768}
                  value={maxTokens}
                  onChange={(event) => setMaxTokens(Math.max(1, Number(event.target.value) || 1))}
                />
              </div>
            </div>

            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="h-4 w-4 accent-primary"
                checked={streaming}
                onChange={(event) => setStreaming(event.target.checked)}
              />
              Stream the response (SSE)
            </label>

            <div className="flex flex-wrap gap-2">
              <Button onClick={run} disabled={running}>
                <Play className="h-4 w-4" /> {running ? "Running…" : "Send request"}
              </Button>
              <Button variant="outline" onClick={stop} disabled={!running}>
                <Square className="h-3.5 w-3.5" /> Stop
              </Button>
            </div>
          </CardContent>
        </Card>

        <div className="space-y-6">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <Zap className="h-4 w-4" aria-hidden /> Output
              </CardTitle>
              <div className="flex flex-wrap items-center gap-2 pt-1 text-xs">
                {requestId && (
                  <Badge variant="outline" className="font-mono">
                    request {requestId}
                  </Badge>
                )}
                {ttftMs !== null && (
                  <Badge variant="secondary" className="gap-1">
                    <Timer className="h-3 w-3" aria-hidden /> TTFT {Math.round(ttftMs)}ms
                  </Badge>
                )}
                {elapsedMs !== null && !running && (
                  <Badge variant="secondary">total {Math.round(elapsedMs)}ms</Badge>
                )}
                {usage?.totalTokens !== undefined && (
                  <Badge variant="secondary">{formatCount(usage.totalTokens)} tokens</Badge>
                )}
                {charge && (
                  <Badge variant="success">cost {formatMoney(charge, chargeCurrency)}</Badge>
                )}
                {detail?.request?.billing_status && (
                  <Badge variant="outline">billing {detail.request.billing_status}</Badge>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              {error && (
                <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive" role="alert">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                  <div>
                    <p className="font-medium">Request failed</p>
                    <p className="break-words text-xs">{error}</p>
                    {needsTopup && (
                      <Link to="/billing" className="mt-1 inline-block text-xs font-medium underline underline-offset-4">
                        Top up wallet
                      </Link>
                    )}
                    {requestId && <p className="mt-1 font-mono text-[11px]">request {requestId}</p>}
                  </div>
                </div>
              )}
              {warning && (
                <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm text-warning" role="status">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                  <p className="text-xs">{warning}</p>
                </div>
              )}
              <div data-testid="playground-output" className="min-h-56 whitespace-pre-wrap break-words rounded-md border bg-muted/30 p-3 text-sm" aria-live="polite">
                {output || (
                  <span className="text-muted-foreground">
                    {running ? "Waiting for the first token…" : "Run a request to see the response."}
                  </span>
                )}
              </div>
              {usage && (
                <p className="text-xs text-muted-foreground">
                  tokens in {formatCount(usage.inputTokens)} / out {formatCount(usage.outputTokens)}
                  {usage.totalTokens !== undefined ? ` / total ${formatCount(usage.totalTokens)}` : ""}
                </p>
              )}
              {rawJson && !streaming && (
                <details className="text-xs">
                  <summary className="cursor-pointer text-muted-foreground">Raw JSON</summary>
                  <pre className="mt-2 max-h-64 overflow-auto rounded-md bg-muted p-3">{rawJson}</pre>
                </details>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <ChevronDown className="h-4 w-4" aria-hidden /> Copy as
              </CardTitle>
              <div className="flex gap-1">
                {(["curl", "python", "js"] as SnippetLanguage[]).map((language) => (
                  <Button
                    key={language}
                    size="sm"
                    variant={snippetLanguage === language ? "secondary" : "ghost"}
                    onClick={() => setSnippetLanguage(language)}
                  >
                    {language}
                  </Button>
                ))}
              </div>
            </CardHeader>
            <CardContent className="space-y-2">
              <Button variant="outline" size="sm" onClick={() => setSnippetOpen((open) => !open)}>
                {snippetOpen ? "Hide" : "Show"} snippet
              </Button>
              {snippetOpen && (
                <>
                  <pre className="max-h-72 overflow-auto rounded-md bg-muted p-3 text-xs">{snippet}</pre>
                  <Button size="sm" variant="secondary" onClick={copySnippet}>
                    {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} Copy
                  </Button>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
