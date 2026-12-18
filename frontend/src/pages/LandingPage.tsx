import { useScrollToHash } from "@/hooks/useScrollToHash";
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  Boxes,
  Check,
  KeyRound,
  Menu,
  Route,
  Search,
  ShieldCheck,
  Wallet,
  Webhook,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, Navigate } from "react-router-dom";

import { API_BASE_URL } from "@/api/client";
import { useAuth } from "@/auth/auth-context";
import { AppLogo } from "@/components/AppLogo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { usePublicModels, usePublicPricing } from "@/hooks/use-public-catalogue";
import { cn } from "@/lib/utils";

// Every claim below maps to a shipped backend capability; no customer names,
// testimonials or usage numbers are shown anywhere on this page.
const FEATURES = [
  {
    icon: Boxes,
    title: "One unified API",
    body: "OpenAI Chat Completions, Responses and Anthropic Messages formats through one base URL and one key.",
  },
  {
    icon: Route,
    title: "Routing with fallback",
    body: "Priority, cheapest or explicit provider selection, with circuit breakers that route around failing providers.",
  },
  {
    icon: Wallet,
    title: "Prepaid wallet",
    body: "Every request reserves, settles and releases funds against an immutable ledger, with spend limits per tenant.",
  },
  {
    icon: BarChart3,
    title: "Usage analytics",
    body: "Tokens, cost and latency per request, broken down by model, provider and API key.",
  },
  {
    icon: KeyRound,
    title: "Secure API keys",
    body: "Scoped keys with expiry and IP allowlists. Secrets are shown once and stored hashed.",
  },
  {
    icon: Webhook,
    title: "Streaming and webhooks",
    body: "Server-sent event streaming in every format, and signed webhooks for account events.",
  },
] as const;

const STEPS = [
  { title: "Create an account", body: "You get your own isolated workspace and a prepaid INR wallet." },
  { title: "Create an API key", body: "Scope it, set an expiry, and restrict it to your server IPs." },
  { title: "Call any model", body: "Point an OpenAI-compatible SDK at the gateway and pick a model." },
] as const;

const API_FORMATS = ["Chat Completions", "Responses", "Messages"] as const;

const PYTHON_SAMPLE = `from openai import OpenAI

client = OpenAI(
    base_url="${API_BASE_URL}/v1",
    api_key="YOUR_GATEWAY_KEY",
)

reply = client.chat.completions.create(
    model="your-model",
    messages=[{"role": "user", "content": "Hello!"}],
)
print(reply.choices[0].message.content)`;

const CURL_SAMPLE = `curl ${API_BASE_URL}/v1/chat/completions \\
  -H "Authorization: Bearer $GATEWAY_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "your-model",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'`;

const NAV = [
  { href: "#features", label: "Features" },
  { href: "#models", label: "Models" },
  { href: "#pricing", label: "Pricing" },
  { href: "#developers", label: "Developers" },
] as const;

function unitPrice(value: string): string {
  const trimmed = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return `₹${trimmed || "0"}`;
}

function SectionHeading({ eyebrow, title, body }: { eyebrow: string; title: string; body?: string }) {
  return (
    <div className="mx-auto max-w-2xl text-center">
      <p className="text-sm font-semibold text-brand">{eyebrow}</p>
      <h2 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h2>
      {body && <p className="mt-3 text-muted-foreground">{body}</p>}
    </div>
  );
}

function CodeWindow() {
  const [tab, setTab] = useState<"python" | "curl">("python");
  return (
    <div className="overflow-hidden rounded-xl border bg-card text-left shadow-xl shadow-brand/5">
      <div className="flex items-center justify-between border-b bg-muted/40 px-3 py-2">
        <div className="flex gap-1.5" aria-hidden>
          <span className="h-2.5 w-2.5 rounded-full bg-muted-foreground/30" />
          <span className="h-2.5 w-2.5 rounded-full bg-muted-foreground/30" />
          <span className="h-2.5 w-2.5 rounded-full bg-muted-foreground/30" />
        </div>
        <div className="flex gap-1" role="tablist" aria-label="Code sample language">
          {(["python", "curl"] as const).map((value) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={tab === value}
              onClick={() => setTab(value)}
              className={cn(
                "rounded px-2 py-0.5 text-xs font-medium transition-colors",
                tab === value ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {value === "python" ? "Python" : "cURL"}
            </button>
          ))}
        </div>
      </div>
      <pre className="overflow-x-auto p-4 text-xs leading-relaxed">
        <code>{tab === "python" ? PYTHON_SAMPLE : CURL_SAMPLE}</code>
      </pre>
    </div>
  );
}

export function LandingPage() {
  useScrollToHash();
  const { status } = useAuth();
  const models = usePublicModels();
  const pricing = usePublicPricing();
  const [menuOpen, setMenuOpen] = useState(false);
  const [query, setQuery] = useState("");

  const providerCount = useMemo(
    () => new Set((pricing.data ?? []).filter((row) => !row.provider_is_mock).map((row) => row.provider_name)).size,
    [pricing.data],
  );
  const modelCount = models.data?.data.length;
  const filteredModels = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const all = models.data?.data ?? [];
    if (!needle) return all;
    return all.filter((model) =>
      [model.display_name, model.model_name].some((field) => field.toLowerCase().includes(needle)),
    );
  }, [models.data, query]);

  // Signed-in users go straight to their dashboard.
  if (status === "authenticated") return <Navigate to="/dashboard" replace />;

  return (
    <div className="min-h-screen bg-background">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:shadow"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4">
          <Link to="/" aria-label="AI Provider Gateway home">
            <AppLogo />
          </Link>
          <nav className="hidden items-center gap-6 text-sm text-muted-foreground md:flex" aria-label="Main">
            {NAV.map((item) => (
              <a key={item.href} href={item.href} className="transition-colors hover:text-foreground">
                {item.label}
              </a>
            ))}
            <a href={`${API_BASE_URL}/docs`} target="_blank" rel="noreferrer" className="transition-colors hover:text-foreground">
              API reference
            </a>
          </nav>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <Button asChild variant="ghost" size="sm" className="hidden sm:inline-flex">
              <Link to="/login">Login</Link>
            </Button>
            <Button asChild size="sm">
              <Link to="/register">Sign up</Link>
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="md:hidden"
              aria-label={menuOpen ? "Close menu" : "Open menu"}
              aria-expanded={menuOpen}
              aria-controls="mobile-nav"
              onClick={() => setMenuOpen((open) => !open)}
            >
              {menuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </Button>
          </div>
        </div>
        {menuOpen && (
          <nav id="mobile-nav" className="border-t px-4 py-3 md:hidden" aria-label="Mobile">
            <ul className="space-y-1 text-sm">
              {NAV.map((item) => (
                <li key={item.href}>
                  <a
                    href={item.href}
                    onClick={() => setMenuOpen(false)}
                    className="block rounded-md px-2 py-2 hover:bg-accent"
                  >
                    {item.label}
                  </a>
                </li>
              ))}
              <li>
                <Link to="/login" className="block rounded-md px-2 py-2 hover:bg-accent">
                  Login
                </Link>
              </li>
            </ul>
          </nav>
        )}
      </header>

      <main id="main">
        {/* Hero */}
        <section className="relative overflow-hidden">
          <div
            className="pointer-events-none absolute inset-x-0 -top-40 -z-10 mx-auto h-[28rem] max-w-4xl rounded-full bg-brand/15 blur-3xl"
            aria-hidden
          />
          <div className="mx-auto grid max-w-6xl items-center gap-12 px-4 py-16 sm:py-24 lg:grid-cols-2">
            <div className="text-center lg:text-left">
              <Badge variant="secondary" className="mb-5 gap-1.5 rounded-full px-3 py-1">
                <span className="h-1.5 w-1.5 rounded-full bg-brand" aria-hidden />
                OpenAI-compatible · Prepaid INR billing
              </Badge>
              <h1 className="text-4xl font-bold tracking-tight sm:text-5xl lg:text-6xl">
                One API for every AI model
              </h1>
              <p className="mx-auto mt-5 max-w-xl text-lg text-muted-foreground lg:mx-0">
                Route, meter and bill model calls across providers behind one endpoint, with a prepaid
                wallet, spend controls and full visibility into every request.
              </p>
              <div className="mt-8 flex flex-wrap justify-center gap-3 lg:justify-start">
                <Button asChild size="lg" className="bg-brand text-brand-foreground hover:bg-brand/90">
                  <Link to="/register">
                    Start building <ArrowRight className="h-4 w-4" />
                  </Link>
                </Button>
                <Button asChild size="lg" variant="outline">
                  <a href="#models">Browse models</a>
                </Button>
              </div>
              <dl className="mx-auto mt-10 grid max-w-md grid-cols-3 gap-4 text-center lg:mx-0 lg:text-left">
                <div>
                  <dt className="text-xs text-muted-foreground">Models</dt>
                  <dd className="text-2xl font-semibold tabular-nums">
                    {modelCount === undefined ? <Skeleton className="mx-auto h-7 w-10 lg:mx-0" /> : modelCount}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Providers</dt>
                  <dd className="text-2xl font-semibold tabular-nums">
                    {pricing.isPending ? <Skeleton className="mx-auto h-7 w-10 lg:mx-0" /> : providerCount || "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">API formats</dt>
                  <dd className="text-2xl font-semibold tabular-nums">{API_FORMATS.length}</dd>
                </div>
              </dl>
            </div>
            <CodeWindow />
          </div>
        </section>

        {/* How it works */}
        <section className="border-y bg-muted/30">
          <ol className="mx-auto grid max-w-6xl gap-6 px-4 py-12 sm:grid-cols-3">
            {STEPS.map((step, index) => (
              <li key={step.title} className="flex gap-4">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand/15 text-sm font-semibold text-brand">
                  {index + 1}
                </span>
                <div>
                  <p className="font-medium">{step.title}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{step.body}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        {/* Features */}
        <section id="features" className="scroll-mt-20 py-20">
          <div className="mx-auto max-w-6xl px-4">
            <SectionHeading
              eyebrow="Platform"
              title="Everything between your app and the model"
              body="The gateway handles routing, metering, billing and keys, so your code only talks to one API."
            />
            <div className="mt-12 grid gap-px overflow-hidden rounded-xl border bg-border sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map((feature) => (
                <div key={feature.title} className="bg-background p-6">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand/10 text-brand">
                    <feature.icon className="h-5 w-5" aria-hidden />
                  </div>
                  <h3 className="mt-4 font-semibold">{feature.title}</h3>
                  <p className="mt-1.5 text-sm text-muted-foreground">{feature.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Models */}
        <section id="models" className="scroll-mt-20 border-t bg-muted/20 py-20">
          <div className="mx-auto max-w-6xl px-4">
            <SectionHeading
              eyebrow="Model catalogue"
              title="Models available right now"
              body="This list comes straight from the live gateway catalogue."
            />
            <div className="mx-auto mt-8 max-w-md">
              <div className="relative">
                <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden />
                <Input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search models"
                  aria-label="Search models"
                  className="pl-9"
                />
              </div>
            </div>
            <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {models.isPending ? (
                Array.from({ length: 6 }, (_, index) => <Skeleton key={index} className="h-16 w-full" />)
              ) : models.isError ? (
                <p className="col-span-full text-center text-sm text-muted-foreground">
                  The catalogue is loading slowly. Refresh in a moment.
                </p>
              ) : filteredModels.length === 0 ? (
                <p className="col-span-full text-center text-sm text-muted-foreground">
                  {query ? "No models match your search." : "No models are enabled yet."}
                </p>
              ) : (
                filteredModels.slice(0, 12).map((model) => (
                  <div key={model.id} className="flex items-center justify-between gap-3 rounded-lg border bg-background p-3">
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium">{model.display_name}</span>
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
            {filteredModels.length > 12 && (
              <p className="mt-4 text-center text-sm text-muted-foreground">
                Showing 12 of {filteredModels.length}.{" "}
                <Link to="/register" className="font-medium text-foreground underline underline-offset-4">
                  Sign up
                </Link>{" "}
                to browse the full catalogue.
              </p>
            )}
          </div>
        </section>

        {/* Pricing */}
        <section id="pricing" className="scroll-mt-20 py-20">
          <div className="mx-auto max-w-6xl px-4">
            <SectionHeading
              eyebrow="Pricing"
              title="Pay per token from a prepaid wallet"
              body="Usage is charged in INR from your prepaid wallet, only for the tokens you use. These are the live rates per 1 million tokens."
            />
            <div className="mx-auto mt-10 grid max-w-5xl gap-8 lg:grid-cols-[1fr_2fr]">
              <ul className="space-y-3 text-sm">
                {[
                  "Funds are reserved before each request and settled on the actual token count",
                  "Failed requests release their reservation",
                  "Every charge appears in your wallet ledger",
                  "Set spend limits to cap usage",
                ].map((item) => (
                  <li key={item} className="flex gap-2">
                    <Check className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
              <div className="overflow-x-auto rounded-xl border">
                {pricing.isPending ? (
                  <div className="space-y-2 p-4">
                    <Skeleton className="h-6 w-full" />
                    <Skeleton className="h-6 w-full" />
                    <Skeleton className="h-6 w-full" />
                  </div>
                ) : pricing.isError ? (
                  <p className="p-4 text-sm text-muted-foreground">Pricing is loading slowly. Refresh in a moment.</p>
                ) : (pricing.data?.length ?? 0) === 0 ? (
                  <p className="p-4 text-sm text-muted-foreground">Prices will appear here once models are priced.</p>
                ) : (
                  <table className="w-full text-sm">
                    <caption className="sr-only">Price per 1 million tokens in INR</caption>
                    <thead className="bg-muted/40">
                      <tr className="text-left text-xs uppercase tracking-wide text-muted-foreground">
                        <th scope="col" className="p-3 font-medium">Model</th>
                        <th scope="col" className="p-3 font-medium">Provider</th>
                        <th scope="col" className="p-3 text-right font-medium">Input / 1M</th>
                        <th scope="col" className="p-3 text-right font-medium">Output / 1M</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pricing.data?.slice(0, 10).map((row) => (
                        <tr key={row.model_id} className="border-t">
                          <td className="max-w-[14rem] truncate p-3 font-medium">{row.display_name}</td>
                          <td className="p-3 text-muted-foreground">
                            <span className="flex items-center gap-1">
                              {row.provider_name}
                              {row.provider_is_mock && <Badge variant="warning">mock</Badge>}
                            </span>
                          </td>
                          <td className="p-3 text-right tabular-nums">{unitPrice(row.input_price_per_million)}</td>
                          <td className="p-3 text-right tabular-nums">{unitPrice(row.output_price_per_million)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* Developers */}
        <section id="developers" className="scroll-mt-20 border-t bg-muted/20 py-20">
          <div className="mx-auto grid max-w-6xl items-center gap-10 px-4 lg:grid-cols-2">
            <div>
              <p className="text-sm font-semibold text-brand">Developers</p>
              <h2 className="mt-2 text-3xl font-semibold tracking-tight">Keep the SDK you already use</h2>
              <p className="mt-3 text-muted-foreground">
                Change the base URL and key, and your existing OpenAI or Anthropic code works with every model
                in the catalogue. Each response carries a gateway request ID you can look up in your dashboard.
              </p>
              <ul className="mt-6 flex flex-wrap gap-2">
                {API_FORMATS.map((format) => (
                  <li key={format}>
                    <Badge variant="secondary" className="rounded-full px-3 py-1">
                      {format}
                    </Badge>
                  </li>
                ))}
              </ul>
              <div className="mt-8 flex flex-wrap gap-3">
                <Button asChild variant="outline">
                  <a href={`${API_BASE_URL}/docs`} target="_blank" rel="noreferrer">
                    <BookOpen className="h-4 w-4" /> API reference
                  </a>
                </Button>
                <Button asChild variant="ghost">
                  <Link to="/register">
                    Get an API key <ArrowRight className="h-4 w-4" />
                  </Link>
                </Button>
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {[
                { icon: ShieldCheck, title: "Isolated workspaces", body: "Each account's keys, usage and wallet are scoped to its own tenant." },
                { icon: KeyRound, title: "Key controls", body: "Expiry, IP allowlists and revocation for every key." },
                { icon: BarChart3, title: "Request explorer", body: "Inspect tokens, cost and latency for each call." },
                { icon: Route, title: "Resilient routing", body: "Circuit breakers skip a provider that keeps failing." },
              ].map((item) => (
                <div key={item.title} className="rounded-xl border bg-background p-5">
                  <item.icon className="h-5 w-5 text-brand" aria-hidden />
                  <p className="mt-3 font-medium">{item.title}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{item.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Final CTA */}
        <section className="py-20">
          <div className="mx-auto max-w-4xl px-4">
            <div className="relative overflow-hidden rounded-2xl border bg-card px-6 py-12 text-center">
              <div className="pointer-events-none absolute inset-0 -z-0 bg-gradient-to-br from-brand/15 via-transparent to-transparent" aria-hidden />
              <h2 className="relative text-3xl font-semibold tracking-tight">Start building in minutes</h2>
              <p className="relative mx-auto mt-3 max-w-xl text-muted-foreground">
                Create an account, create an API key, and make your first call with the SDK you already use.
              </p>
              <div className="relative mt-8 flex flex-wrap justify-center gap-3">
                <Button asChild size="lg" className="bg-brand text-brand-foreground hover:bg-brand/90">
                  <Link to="/register">
                    Create free account <ArrowRight className="h-4 w-4" />
                  </Link>
                </Button>
                <Button asChild size="lg" variant="outline">
                  <Link to="/login">Sign in</Link>
                </Button>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t">
        <div className="mx-auto grid max-w-6xl gap-8 px-4 py-12 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-3">
            <AppLogo />
            <p className="max-w-xs text-sm text-muted-foreground">
              A unified, metered gateway to AI models with prepaid billing.
            </p>
          </div>
          <div>
            <p className="text-sm font-semibold">Product</p>
            <ul className="mt-3 space-y-2 text-sm text-muted-foreground">
              <li><a href="#features" className="hover:text-foreground">Features</a></li>
              <li><a href="#models" className="hover:text-foreground">Models</a></li>
              <li><a href="#pricing" className="hover:text-foreground">Pricing</a></li>
            </ul>
          </div>
          <div>
            <p className="text-sm font-semibold">Developers</p>
            <ul className="mt-3 space-y-2 text-sm text-muted-foreground">
              <li>
                <a href={`${API_BASE_URL}/docs`} target="_blank" rel="noreferrer" className="hover:text-foreground">
                  API reference
                </a>
              </li>
              <li>
                <a href={`${API_BASE_URL}/openapi.json`} target="_blank" rel="noreferrer" className="hover:text-foreground">
                  OpenAPI spec
                </a>
              </li>
            </ul>
          </div>
          <div>
            <p className="text-sm font-semibold">Account</p>
            <ul className="mt-3 space-y-2 text-sm text-muted-foreground">
              <li><Link to="/register" className="hover:text-foreground">Create account</Link></li>
              <li><Link to="/login" className="hover:text-foreground">Login</Link></li>
            </ul>
          </div>
        </div>
        <div className="border-t">
          <p className="mx-auto max-w-6xl px-4 py-4 text-xs text-muted-foreground">
            © {new Date().getFullYear()} AI Provider Gateway
          </p>
        </div>
      </footer>
    </div>
  );
}
