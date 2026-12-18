import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";

import { isApiError } from "@/api/errors";
import { useAuth } from "@/auth/auth-context";
import { ConnectionStatus } from "@/components/ConnectionStatus";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useBackendReadiness } from "@/hooks/use-backend-readiness";
import { loginErrorMessage } from "@/lib/auth-errors";

const schema = z.object({
  email: z.string().email("Enter a valid email address"),
  password: z.string().min(1, "Password is required"),
});

type FormValues = z.infer<typeof schema>;

/**
 * Hidden admin portal sign-in. Only super_admin accounts are accepted; the
 * backend independently returns 403 on every /admin API for other roles.
 */
export function AdminLoginPage() {
  const { login, status } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<"idle" | "waiting" | "submitting">("idle");
  const inFlight = useRef(false);
  const readiness = useBackendReadiness();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });

  useEffect(() => {
    if (status === "authenticated") navigate("/admin", { replace: true });
  }, [status, navigate]);

  const onSubmit = handleSubmit(async (values) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    try {
      setPhase("waiting");
      const ready = await readiness.ensureReady();
      if (ready === "aborted") return;
      if (ready !== "ready") {
        setError("The server is not reachable yet. Press Retry above, then sign in again.");
        return;
      }
      setPhase("submitting");
      await login(values.email, values.password);
      navigate("/admin", { replace: true });
    } catch (caught) {
      if (isApiError(caught) && caught.status === 403) {
        setError("Not authorized: this account is not a super administrator.");
        return;
      }
      setError(loginErrorMessage(caught));
    } finally {
      inFlight.current = false;
      setPhase("idle");
    }
  });

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <Card className="w-full max-w-sm">
        <CardHeader className="space-y-1">
          <div className="mb-2 flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <ShieldCheck className="h-5 w-5" aria-hidden />
          </div>
          <CardTitle className="text-xl">Admin portal</CardTitle>
          <CardDescription>Restricted to super administrators.</CardDescription>
        </CardHeader>
        <CardContent>
          <ConnectionStatus className="mb-4" state={readiness.state} onRetry={() => void readiness.retry()} />
          <form onSubmit={onSubmit} className="space-y-4" noValidate aria-busy={phase !== "idle"}>
            <div className="space-y-2">
              <Label htmlFor="admin-email">Email</Label>
              <Input id="admin-email" type="email" autoComplete="email" {...register("email")} />
              {errors.email && <p className="text-xs text-destructive">{errors.email.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="admin-password">Password</Label>
              <Input id="admin-password" type="password" autoComplete="current-password" {...register("password")} />
              {errors.password && <p className="text-xs text-destructive">{errors.password.message}</p>}
            </div>
            {error && (
              <p className="rounded-md border border-destructive/40 bg-destructive/10 p-2 text-xs text-destructive" role="alert">
                {error}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={phase !== "idle"}>
              {phase === "waiting" ? "Waiting for server…" : phase === "submitting" ? "Signing in…" : "Sign in to admin"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
