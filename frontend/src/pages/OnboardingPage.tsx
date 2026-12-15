import { ArrowRight, KeyRound, Rocket, Wallet, TerminalSquare } from "lucide-react";
import { Link } from "react-router-dom";

import { API_BASE_URL } from "@/api/client";
import { useAuth } from "@/auth/auth-context";
import { useWallet } from "@/hooks/use-wallet";
import { formatMoney } from "@/lib/money";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const STEPS = [
  {
    icon: Wallet,
    title: "Top up your wallet",
    body: "Requests are prepaid: every call reserves, settles and releases funds from your wallet.",
    to: "/billing",
    cta: "Open billing",
  },
  {
    icon: KeyRound,
    title: "Create an API key",
    body: "Keys authenticate gateway calls. They are shown once and support scopes, expiry and spend caps.",
    to: "/keys",
    cta: "Create a key",
  },
  {
    icon: TerminalSquare,
    title: "Try the playground",
    body: "Send a streaming request to Chat Completions, Responses or Messages and watch it render.",
    to: "/playground",
    cta: "Open playground",
  },
];

export function OnboardingPage() {
  const { user } = useAuth();
  const wallet = useWallet();

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader
        title={`Welcome${user?.fullName ? `, ${user.fullName}` : ""}!`}
        description="Three steps to your first request."
        actions={
          <Button asChild variant="outline">
            <Link to="/dashboard">
              Skip to dashboard <ArrowRight className="h-4 w-4" />
            </Link>
          </Button>
        }
      />

      <Card>
        <CardHeader className="pb-2">
          <CardDescription>Current wallet balance</CardDescription>
          <CardTitle className="text-3xl tabular-nums">
            {wallet.data ? formatMoney(wallet.data.balance, wallet.data.currency) : "…"}
          </CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          New accounts may receive a sign-up credit (configurable with SIGNUP_CREDIT).
        </CardContent>
      </Card>

      <ol className="space-y-3">
        {STEPS.map((step, index) => (
          <li key={step.title}>
            <Card>
              <CardHeader className="flex-row items-start justify-between gap-3 space-y-0 pb-2">
                <div className="flex items-start gap-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-secondary text-sm font-semibold">
                    {index + 1}
                  </span>
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <step.icon className="h-4 w-4" aria-hidden /> {step.title}
                    </CardTitle>
                    <CardDescription className="mt-1">{step.body}</CardDescription>
                  </div>
                </div>
                <Button asChild size="sm" variant="outline" className="shrink-0">
                  <Link to={step.to}>{step.cta}</Link>
                </Button>
              </CardHeader>
            </Card>
          </li>
        ))}
      </ol>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="flex items-center gap-2 text-base">
            <Rocket className="h-4 w-4" aria-hidden /> First request (curl)
          </CardTitle>
          <CardDescription>Replace the key and model with your own.</CardDescription>
        </CardHeader>
        <CardContent>
          <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{`curl ${API_BASE_URL}/v1/chat/completions \\
  -H "Authorization: Bearer $GATEWAY_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "your-model",
    "messages": [{"role": "user", "content": "Hello!"}],
    "max_completion_tokens": 64
  }'`}</pre>
        </CardContent>
      </Card>
    </div>
  );
}
