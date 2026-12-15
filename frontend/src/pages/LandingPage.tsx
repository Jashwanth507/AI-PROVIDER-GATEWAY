import {
  ArrowRight,
  BarChart3,
  Boxes,
  Route,
  Wallet,
  Zap,
} from "lucide-react";
import { Link, Navigate } from "react-router-dom";

import { API_BASE_URL } from "@/api/client";
import { useAuth } from "@/auth/auth-context";
import { AppLogo } from "@/components/AppLogo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { usePublicModels, usePublicPricing } from "@/hooks/use-public-catalogue";
import { formatMoney } from "@/lib/money";

const FEATURES = [
  { icon: Boxes, title: "Unified API", body: "Chat Completions, Responses and Anthropic Messages through one endpoint and one key." },
  { icon: Route, title: "Smart routing", body: "Priority, cheapest or explicit provider selection with circuit breakers and safe fallbacks." },
  { icon: Wallet, title: "Prepaid wallet", body: "Reserve → settle → release on every request, with an immutable ledger and spend caps." },
  { icon: BarChart3, title: "Usage analytics", body: "Per-request tokens, cost and latency, searchable by model, provider and key." },
];

const CODE_SAMPLE = `curl ${API_BASE_URL}/v1/chat/completions \\
  -H "Authorization: Bearer $GATEWAY_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "your-model",
    "messages": [{"role": "user", "content": "Hello!"}],
    "max_completion_tokens": 64
  }'`;

function unitPrice(value: string): string {
  const trimmed = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return `₹${trimmed || "0"}`;
}

export function LandingPage() {
  const { status } = useAuth();
  const models = usePublicModels();
  const pricing = usePublicPricing();

  // Signed-in users go straight to their dashboard.
  if (status === "authenticated") return <Navigate to="/dashboard" replace />;

  return (
    <div className="min-h-screen bg-background">
      <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <AppLogo />
          <nav className="flex items-center gap-2" aria-label="Account">
            <ThemeToggle />
            <Button asChild variant="ghost" size="sm">
              <Link to="/login">Login</Link>
            </Button>
            <Button asChild size="sm">
              <Link to="/register">Sign up</Link>
            </Button>
          </nav>
        </div>
      </header>

      <main>
        {/* Hero */}
        <section className="mx-auto max-w-6xl px-4 py-16 text-center sm:py-24">
          <Badge variant="secondary" className="mb-4 gap-1">
            <Zap className="h-3 w-3" aria-hidden /> AI Provider Gateway
          </Badge>
          <h1 className="mx-auto max-w-3xl text-4xl font-bold tracking-tight sm:text-5xl">
            One API for every AI model
          </h1>
          <p className="mx-auto mt-4 max-w-2xl text-muted-foreground">
            Route, meter and bill model calls across providers behind a single OpenAI-compatible
            interface, with a prepaid wallet and full request visibility.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Button asChild size="lg">
              <Link to="/register">
                Start building <ArrowRight className="h-4 w-4" />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline">
              <Link to="/login">Sign in</Link>
            </Button>
          </div>
          <pre className="mx-auto mt-10 max-w-3xl overflow-x-auto rounded-xl border bg-muted/40 p-4 text-left text-xs">
            {CODE_SAMPLE}
          </pre>
        </section>

        {/* Features */}
        <section className="border-t bg-muted/20">
          <div className="mx-auto grid max-w-6xl gap-4 px-4 py-14 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((feature) => (
              <Card key={feature.title}>
                <CardHeader className="pb-2">
                  <feature.icon className="h-5 w-5 text-primary" aria-hidden />
                  <CardTitle className="text-base">{feature.title}</CardTitle>
                  <CardDescription>{feature.body}</CardDescription>
                </CardHeader>
              </Card>
            ))}
          </div>
        </section>

        {/* Live models + pricing */}
        <section className="mx-auto max-w-6xl px-4 py-14">
          <div className="grid gap-8 lg:grid-cols-2">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">Available models</h2>
              <p className="mt-1 text-sm text-muted-foreground">Pulled live from the gateway catalogue.</p>
              <div className="mt-4 space-y-2">
                {models.isPending ? (
                  <>
                    <Skeleton className="h-9 w-full" />
                    <Skeleton className="h-9 w-full" />
                    <Skeleton className="h-9 w-full" />
                  </>
                ) : models.isError ? (
                  <p className="text-sm text-destructive">Catalogue unavailable right now.</p>
                ) : (models.data?.data.length ?? 0) === 0 ? (
                  <p className="text-sm text-muted-foreground">No models are enabled yet.</p>
                ) : (
                  models.data?.data.slice(0, 8).map((model) => (
                    <div key={model.id} className="flex items-center justify-between gap-2 rounded-md border p-2.5 text-sm">
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{model.display_name}</span>
                        <span className="block truncate font-mono text-xs text-muted-foreground">{model.model_name}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1">
                        {model.provider_is_mock && <Badge variant="warning">mock</Badge>}
                        {model.supports_streaming && <Badge variant="secondary">stream</Badge>}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div>
              <h2 className="text-2xl font-semibold tracking-tight">Pricing</h2>
              <p className="mt-1 text-sm text-muted-foreground">Active sell prices per 1M tokens (INR).</p>
              <div className="mt-4 overflow-x-auto rounded-md border">
                {pricing.isPending ? (
                  <div className="space-y-2 p-3">
                    <Skeleton className="h-6 w-full" />
                    <Skeleton className="h-6 w-full" />
                  </div>
                ) : pricing.isError ? (
                  <p className="p-3 text-sm text-destructive">Pricing unavailable right now.</p>
                ) : (pricing.data?.length ?? 0) === 0 ? (
                  <p className="p-3 text-sm text-muted-foreground">No active prices yet.</p>
                ) : (
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                        <th className="p-2.5 font-medium">Model</th>
                        <th className="p-2.5 font-medium">Provider</th>
                        <th className="p-2.5 text-right font-medium">Input</th>
                        <th className="p-2.5 text-right font-medium">Output</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pricing.data?.slice(0, 8).map((row) => (
                        <tr key={row.model_id} className="border-b last:border-0">
                          <td className="max-w-[12rem] truncate p-2.5">{row.display_name}</td>
                          <td className="p-2.5">
                            <span className="flex items-center gap-1 text-xs">
                              {row.provider_name}
                              {row.provider_is_mock && <Badge variant="warning">mock</Badge>}
                            </span>
                          </td>
                          <td className="p-2.5 text-right tabular-nums">{unitPrice(row.input_price_per_million)}</td>
                          <td className="p-2.5 text-right tabular-nums">{unitPrice(row.output_price_per_million)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
              <p className="mt-2 text-xs text-muted-foreground">
                Wallet balance shown in {formatMoney("0", "INR")} format; prices are per 1M tokens.
              </p>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-6 text-xs text-muted-foreground">
          <span>AI Provider Gateway</span>
          <span className="flex gap-3">
            <Link to="/login" className="hover:text-foreground">Login</Link>
            <Link to="/register" className="hover:text-foreground">Sign up</Link>
            <a href={`${API_BASE_URL}/docs`} className="hover:text-foreground" target="_blank" rel="noreferrer">
              API docs
            </a>
          </span>
        </div>
      </footer>
    </div>
  );
}
