import { BookOpen, ExternalLink, KeyRound, TerminalSquare } from "lucide-react";

import { API_BASE_URL } from "@/api/client";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const chatCurl = `curl ${API_BASE_URL}/v1/chat/completions \\
  -H "Authorization: Bearer $GATEWAY_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "tb-gemini-3-6-flash",
    "messages": [{"role": "user", "content": "Hello!"}],
    "max_completion_tokens": 64
  }'`;

const streamJs = `const response = await fetch(\`\${API_BASE_URL}/v1/chat/completions\`, {
  method: "POST",
  headers: {
    Authorization: \`Bearer \${apiKey}\`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({ model, messages, stream: true }),
});
const reader = response.body!.getReader();
const decoder = new TextDecoder();
for (;;) {
  const { done, value } = await reader.read();
  if (done) break;
  for (const line of decoder.decode(value).split("\\n")) {
    if (!line.startsWith("data: ")) continue;
    const data = line.slice(6);
    if (data === "[DONE]") return;
    const chunk = JSON.parse(data);
    console.log(chunk.choices?.[0]?.delta?.content ?? "");
  }
}`;

const ERRORS = [
  ["400", "Malformed request / invalid webhook signature / capability_not_supported"],
  ["401", "Missing or invalid API key or JWT"],
  ["402", "spend_limit_reached or insufficient wallet balance"],
  ["403", "Scope missing, admin-only route, ip_not_allowed, key revoked"],
  ["404", "Unknown id (tenant-scoped lookup never reveals other tenants)"],
  ["409", "Conflict (duplicate email, inactive wallet, currency mismatch)"],
  ["422", "Validation error on request fields"],
  ["429", "Rate limited — honour the Retry-After header"],
  ["5xx", "Provider or server failure — include the request id when reporting"],
];

export function DocsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader
        title="Docs"
        description="Quickstart, auth, endpoints, streaming and error codes."
        crumbs={[{ label: "Dashboard", to: "/dashboard" }, { label: "Docs" }]}
        actions={
          <Button asChild variant="outline">
            <a href={`${API_BASE_URL}/docs`} target="_blank" rel="noreferrer">
              OpenAPI reference <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <TerminalSquare className="h-4 w-4" aria-hidden /> Quickstart
          </CardTitle>
          <CardDescription>Base URL: <code className="font-mono">{API_BASE_URL}</code></CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <ol className="list-decimal space-y-1 pl-5">
            <li>Sign in (or register a tenant) to get a dashboard JWT.</li>
            <li>Create a gateway API key under <span className="font-medium">API Keys</span>.</li>
            <li>Call the unified API with that key:</li>
          </ol>
          <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{chatCurl}</pre>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <KeyRound className="h-4 w-4" aria-hidden /> Authentication
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="secondary">Dashboard JWT</Badge>
            <span>
              for <code>/auth/*</code>, <code>/api-keys</code>, <code>/v1/webhooks</code> and{" "}
              <code>/admin/*</code>.
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="secondary">API key</Badge>
            <span>
              (<code>aig_live_…</code>) for every <code>/v1/*</code> gateway call: chat, responses,
              messages, models, wallet, billing, playground and request inspection.
            </span>
          </div>
          <p className="text-muted-foreground">
            Keys support scopes (<code>models:read</code>, <code>gateway:invoke</code>), expiry,
            IP allowlists and spend caps. They are stored hashed and shown once.
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <BookOpen className="h-4 w-4" aria-hidden /> Endpoints
          </CardTitle>
          <CardDescription>
            Full machine-readable list at <code>/openapi.json</code>; the complete field-level
            contract is in <code>docs/frontend-api-contract.md</code>.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-2 text-sm sm:grid-cols-2">
          {[
            ["POST /v1/chat/completions", "OpenAI-compatible chat (+ stream)"],
            ["POST /v1/responses", "OpenAI Responses API (+ stream)"],
            ["POST /v1/messages", "Anthropic Messages API (+ stream)"],
            ["GET /v1/models", "Catalogue with capability filters"],
            ["GET /v1/wallet", "Balance, available, reserved"],
            ["GET /v1/wallet/transactions", "Ledger history (limit/offset)"],
            ["POST /v1/wallet/topups", "Razorpay top-up order"],
            ["GET /v1/requests/{id}", "Request ↔ usage ↔ ledger inspection"],
            ["GET/POST /v1/webhooks", "Signed outgoing webhooks"],
            ["GET /admin/*", "Super-admin analytics, wallets, pricing, reconciliation…"],
          ].map(([endpoint, description]) => (
            <div key={endpoint} className="rounded-md border p-2">
              <div className="font-mono text-xs">{endpoint}</div>
              <div className="text-xs text-muted-foreground">{description}</div>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Streaming</CardTitle>
          <CardDescription>
            Send <code>&quot;stream&quot;: true</code>; the response is Server-Sent Events.
            <code> data: [DONE]</code> is sent only after billing is finalized.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{streamJs}</pre>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Error codes</CardTitle>
          <CardDescription>
            Errors use <code>{`{"error": {"message","type","param","code"}, "request_id"}`}</code>.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                <th className="py-2 pr-4 font-medium">Status</th>
                <th className="py-2 font-medium">Meaning</th>
              </tr>
            </thead>
            <tbody>
              {ERRORS.map(([status, meaning]) => (
                <tr key={status} className="border-b last:border-0">
                  <td className="py-2 pr-4 font-mono text-xs">{status}</td>
                  <td className="py-2">{meaning}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}
