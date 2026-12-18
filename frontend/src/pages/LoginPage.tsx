import { zodResolver } from "@hookform/resolvers/zod";
import { GoogleLogin } from "@react-oauth/google";
import { Eye, EyeOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";
import { ArrowRight, KeyRound, ShieldCheck, Waypoints } from "lucide-react";

import { mapApiError } from "@/api/errors";
import { useAuth } from "@/auth/auth-context";
import { AppLogo } from "@/components/AppLogo";
import { ConnectionStatus } from "@/components/ConnectionStatus";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useBackendReadiness } from "@/hooks/use-backend-readiness";
import { loginErrorMessage } from "@/lib/auth-errors";

const schema = z.object({
  email: z.string().email("Enter a valid email address"),
  password: z.string().min(1, "Password is required"),
});

type FormValues = z.infer<typeof schema>;

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined;

export function LoginPage() {
  const { login, loginWithGoogle, status } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from;
  const message = (location.state as { message?: string } | null)?.message;
  const prefillEmail = (location.state as { email?: string } | null)?.email ?? "";
  const [showPassword, setShowPassword] = useState(false);
  const [phase, setPhase] = useState<"idle" | "waiting" | "submitting">("idle");
  const [formError, setFormError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const readiness = useBackendReadiness();

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { email: prefillEmail, password: "" },
  });

  useEffect(() => {
    if (status === "authenticated") {
      navigate(from ?? "/dashboard", { replace: true });
    }
  }, [status, from, navigate]);

  const onSubmit = handleSubmit(async (values) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setFormError(null);
    try {
      setPhase("waiting");
      const ready = await readiness.ensureReady();
      if (ready === "aborted") return;
      if (ready !== "ready") {
        setFormError(
          ready === "offline"
            ? "You appear to be offline. Check your connection and try again."
            : "The server is not reachable yet. Press Retry above, then sign in again.",
        );
        return;
      }
      setPhase("submitting");
      await login(values.email, values.password);
      toast.success("Signed in");
    } catch (error) {
      setFormError(loginErrorMessage(error));
    } finally {
      inFlight.current = false;
      setPhase("idle");
    }
  });

  const onGoogle = async (credential: string | undefined) => {
    if (!credential) return;
    try {
      await loginWithGoogle(credential);
      toast.success("Signed in with Google");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  return (
    <div className="grid min-h-screen bg-background lg:grid-cols-2">
      <div className="relative hidden flex-col justify-between overflow-hidden bg-primary p-10 text-primary-foreground lg:flex">
        <div className="flex items-center gap-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary-foreground/10">
            <Waypoints className="h-5 w-5" aria-hidden />
          </div>
          <span className="text-lg font-semibold">AI Provider Gateway</span>
        </div>
        <div className="max-w-md space-y-6">
          <h1 className="text-3xl font-semibold leading-tight">One API for every AI model.</h1>
          <p className="text-sm text-primary-foreground/70">
            Route, meter and bill model calls across providers with a prepaid wallet,
            spend controls and full request visibility.
          </p>
          <ul className="space-y-3 text-sm text-primary-foreground/80">
            <li className="flex items-center gap-2">
              <KeyRound className="h-4 w-4" aria-hidden /> API-key management with scopes, expiry and IP allowlists
            </li>
            <li className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4" aria-hidden /> Tenant-isolated workspaces with prepaid billing
            </li>
            <li className="flex items-center gap-2">
              <ArrowRight className="h-4 w-4" aria-hidden /> Streaming playground for Chat, Responses and Messages
            </li>
          </ul>
        </div>
        <p className="text-xs text-primary-foreground/75">Prepaid billing · reconciliation · observability</p>
      </div>

      <div className="flex flex-col">
        <div className="flex justify-end p-4">
          <ThemeToggle />
        </div>
        <div className="flex flex-1 items-center justify-center px-4 pb-16">
          <div className="w-full max-w-sm space-y-6">
            <div className="flex justify-center lg:hidden">
              <AppLogo />
            </div>
            <div className="space-y-1 text-center lg:text-left">
              <h2 className="text-2xl font-semibold tracking-tight">Sign in</h2>
              <p className="text-sm text-muted-foreground">Welcome back. Use your gateway account.</p>
            </div>
            {message && (
              <p className="rounded-md border border-success/40 bg-success/10 p-2.5 text-sm text-success" role="status">
                {message}
              </p>
            )}
            <ConnectionStatus state={readiness.state} onRetry={() => void readiness.retry()} />
            <form onSubmit={onSubmit} className="space-y-4" noValidate aria-busy={phase !== "idle"}>
              <div className="space-y-2">
                <Label htmlFor="email">Email</Label>
                <Input
                  id="email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  aria-invalid={Boolean(errors.email)}
                  aria-describedby={errors.email ? "email-error" : undefined}
                  {...register("email")}
                />
                {errors.email && (
                  <p id="email-error" className="text-xs text-destructive" role="alert">
                    {errors.email.message}
                  </p>
                )}
              </div>
              <div className="space-y-2">
                <Label htmlFor="password">Password</Label>
                <div className="relative">
                  <Input
                    id="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    placeholder="••••••••"
                    aria-invalid={Boolean(errors.password)}
                    aria-describedby={errors.password ? "password-error" : undefined}
                    {...register("password")}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((value) => !value)}
                    className="absolute right-2 top-2 text-muted-foreground hover:text-foreground"
                    aria-label={showPassword ? "Hide characters" : "Show characters"}
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                {errors.password && (
                  <p id="password-error" className="text-xs text-destructive" role="alert">
                    {errors.password.message}
                  </p>
                )}
              </div>
              {formError && (
                <p
                  className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-sm text-destructive"
                  role="alert"
                  data-testid="login-error"
                >
                  {formError}
                </p>
              )}
              <Button type="submit" className="w-full" disabled={phase !== "idle"}>
                {phase === "waiting" ? "Waiting for server…" : phase === "submitting" ? "Signing in…" : "Sign in"}
              </Button>
            </form>

            {/* Google sign-in only renders when a client id is configured. */}
            {GOOGLE_CLIENT_ID && (
              <>
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <div className="h-px flex-1 bg-border" />
                  or
                  <div className="h-px flex-1 bg-border" />
                </div>
                <div className="flex justify-center">
                  <GoogleLogin
                    onSuccess={(response) => void onGoogle(response.credential)}
                    onError={() => toast.error("Google sign-in failed. Please use email and password.")}
                    theme="outline"
                    size="large"
                    text="continue_with"
                    shape="rectangular"
                    width="320"
                  />
                </div>
              </>
            )}

            <p className="text-center text-sm text-muted-foreground">
              Don&apos;t have an account?{" "}
              <Link to="/register" className="font-medium text-foreground underline underline-offset-4">
                Register
              </Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
