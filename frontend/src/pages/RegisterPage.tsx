import { zodResolver } from "@hookform/resolvers/zod";
import { GoogleLogin } from "@react-oauth/google";
import { AlertTriangle, Eye, EyeOff, UserPlus } from "lucide-react";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { apiRequest, type UserResponse } from "@/api/client";
import { isApiError, mapApiError } from "@/api/errors";
import { useAuth } from "@/auth/auth-context";
import { AppLogo } from "@/components/AppLogo";
import { ConnectionStatus } from "@/components/ConnectionStatus";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useBackendReadiness } from "@/hooks/use-backend-readiness";
import { passwordStrength } from "@/lib/password-strength";
import { cn } from "@/lib/utils";

// Mirrors backend/app/schemas/auth.py (PASSWORD_MIN_LENGTH / _MAX_LENGTH).
const PASSWORD_MIN_LENGTH = 8;
const PASSWORD_MAX_LENGTH = 128;

/** Registration POST timeout. A timeout makes the outcome unknown. */
const REGISTER_TIMEOUT_MS = 30_000;

const schema = z
  .object({
    name: z.string().min(1, "Name is required").max(255),
    email: z.string().email("Enter a valid email address"),
    password: z
      .string()
      .min(PASSWORD_MIN_LENGTH, `At least ${PASSWORD_MIN_LENGTH} characters`)
      .max(PASSWORD_MAX_LENGTH, `At most ${PASSWORD_MAX_LENGTH} characters`)
      .regex(/[A-Za-z]/, "Must contain a letter")
      .regex(/\d/, "Must contain a digit"),
    confirm_password: z.string().min(1, "Confirm your password"),
  })
  .refine((values) => values.password === values.confirm_password, {
    message: "Passwords do not match",
    path: ["confirm_password"],
  });

type FormValues = z.infer<typeof schema>;

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined;

const STRENGTH_COLORS = ["bg-muted", "bg-destructive", "bg-warning", "bg-primary", "bg-success"];

type Outcome =
  | { kind: "ambiguous"; email: string }
  | { kind: "not_reachable"; title: string; message: string }
  | { kind: "error"; title: string; message: string; requestId?: string };

type Phase = "idle" | "waiting" | "submitting" | "checking";

const FORM_FIELDS = new Set(["name", "email", "password"]);

export function RegisterPage() {
  const { login, loginWithGoogle } = useAuth();
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // Synchronous guard: React state updates are async, so a fast double click
  // could otherwise send two registration POSTs.
  const inFlight = useRef(false);
  const readiness = useBackendReadiness();

  const {
    register,
    handleSubmit,
    watch,
    getValues,
    setError,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", email: "", password: "", confirm_password: "" },
  });

  const strength = passwordStrength(watch("password") ?? "");
  const ambiguous = outcome?.kind === "ambiguous";
  const busy = phase !== "idle";

  const finishSignIn = async (email: string, password: string) => {
    try {
      await login(email, password);
      navigate("/onboarding", { replace: true });
    } catch {
      // The account exists; only the automatic sign-in failed.
      navigate("/login", {
        replace: true,
        state: { message: "Account created. Please sign in.", email },
      });
    }
  };

  const onSubmit = handleSubmit(async (values) => {
    // Never resubmit while a previous outcome is unknown.
    if (inFlight.current || ambiguous) return;
    inFlight.current = true;
    setOutcome(null);
    try {
      setPhase("waiting");
      const ready = await readiness.ensureReady();
      if (ready === "aborted") return;
      if (ready !== "ready") {
        // Nothing was sent, so resubmitting later is safe.
        setOutcome({
          kind: "not_reachable",
          title: ready === "offline" ? "You appear to be offline" : "Server not reachable yet",
          message:
            "Your account was not created and nothing was sent. Your details are kept; press Retry above, then submit again.",
        });
        return;
      }

      setPhase("submitting");
      try {
        await apiRequest<UserResponse>("/auth/register", {
          method: "POST",
          token: null,
          timeoutMs: REGISTER_TIMEOUT_MS,
          body: {
            name: values.name.trim(),
            email: values.email,
            password: values.password,
            tenant_name: `${values.name.trim()}'s workspace`,
          },
        });
      } catch (error) {
        if (isApiError(error) && error.status === 0) {
          // Timeout or dropped connection after the request left the browser:
          // the server may have created the account. Do NOT retry the POST.
          setOutcome({ kind: "ambiguous", email: values.email });
          return;
        }
        if (isApiError(error) && error.status === 409 && /email/i.test(error.message)) {
          setError("email", {
            type: "server",
            message: "An account with this email already exists. Sign in instead.",
          });
          return;
        }
        if (isApiError(error) && error.status === 422 && error.param && FORM_FIELDS.has(error.param)) {
          setError(error.param as keyof FormValues, { type: "server", message: error.message });
          return;
        }
        const mapped = mapApiError(error);
        setOutcome({ kind: "error", title: mapped.title, message: mapped.message, requestId: mapped.requestId });
        return;
      }

      await finishSignIn(values.email, values.password);
    } finally {
      inFlight.current = false;
      setPhase("idle");
    }
  });

  /**
   * Safe status check after an ambiguous result: signing in with the same
   * credentials creates nothing. Success means the account exists; 401 means
   * it was not created and submitting again is safe.
   */
  const checkAccount = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setPhase("checking");
    const { email, password } = getValues();
    try {
      const ready = await readiness.ensureReady();
      if (ready !== "ready") {
        toast.error("Server still not reachable", { description: "Wait a moment and check again." });
        return;
      }
      try {
        await login(email, password);
        toast.success("Your account was created");
        navigate("/onboarding", { replace: true });
      } catch (error) {
        if (isApiError(error) && error.status === 401) {
          setOutcome(null);
          toast.info("No account was created", { description: "You can submit the form again." });
          return;
        }
        const mapped = mapApiError(error);
        toast.error(mapped.title, { description: mapped.message });
      }
    } finally {
      inFlight.current = false;
      setPhase("idle");
    }
  };

  const onGoogle = async (credential: string | undefined) => {
    if (!credential) return;
    try {
      await loginWithGoogle(credential);
      navigate("/dashboard");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  const submitLabel =
    phase === "waiting"
      ? "Waiting for server…"
      : phase === "submitting"
        ? "Creating account…"
        : "Create account";

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <div className="flex justify-end p-4">
        <ThemeToggle />
      </div>
      <div className="flex flex-1 items-center justify-center px-4 pb-16">
        <div className="w-full max-w-sm space-y-6">
          <div className="flex justify-center">
            <AppLogo />
          </div>
          <div className="space-y-1 text-center">
            <h1 className="text-2xl font-semibold tracking-tight">Create your account</h1>
            <p className="text-sm text-muted-foreground">
              A tenant and prepaid wallet are created for you.
            </p>
          </div>

          <ConnectionStatus state={readiness.state} onRetry={() => void readiness.retry()} />

          <form onSubmit={onSubmit} className="space-y-4" noValidate aria-busy={busy}>
            <div className="space-y-2">
              <Label htmlFor="reg-name">Name</Label>
              <Input id="reg-name" autoComplete="name" aria-invalid={Boolean(errors.name)} {...register("name")} />
              {errors.name && <p className="text-xs text-destructive" role="alert">{errors.name.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="reg-email">Email</Label>
              <Input id="reg-email" type="email" autoComplete="email" aria-invalid={Boolean(errors.email)} {...register("email")} />
              {errors.email && <p className="text-xs text-destructive" role="alert">{errors.email.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="reg-password">Password</Label>
              <div className="relative">
                <Input
                  id="reg-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  aria-invalid={Boolean(errors.password)}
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
              <div className="flex items-center gap-1.5" aria-hidden>
                {[0, 1, 2, 3].map((index) => (
                  <span
                    key={index}
                    className={cn(
                      "h-1.5 flex-1 rounded-full",
                      index < strength.score ? STRENGTH_COLORS[strength.score] : "bg-muted",
                    )}
                  />
                ))}
              </div>
              <p className="text-xs text-muted-foreground" aria-live="polite">
                Strength: {strength.label}
              </p>
              {errors.password && <p className="text-xs text-destructive" role="alert">{errors.password.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="reg-confirm">Confirm password</Label>
              <Input
                id="reg-confirm"
                type="password"
                autoComplete="new-password"
                aria-invalid={Boolean(errors.confirm_password)}
                {...register("confirm_password")}
              />
              {errors.confirm_password && (
                <p className="text-xs text-destructive" role="alert">{errors.confirm_password.message}</p>
              )}
            </div>
            {outcome && outcome.kind !== "ambiguous" && (
              <div
                className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm"
                role="alert"
                data-testid="register-error"
              >
                <p className="font-medium">{outcome.title}</p>
                <p className="text-xs text-muted-foreground">
                  {outcome.message}
                  {outcome.kind === "error" && outcome.requestId ? ` (request ${outcome.requestId})` : ""}
                </p>
              </div>
            )}

            {ambiguous && (
              <div
                className="space-y-3 rounded-md border border-warning/50 bg-warning/10 p-3 text-sm"
                role="alert"
                data-testid="register-ambiguous"
              >
                <div className="flex gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
                  <div className="space-y-1">
                    <p className="font-medium">We could not confirm whether your account was created</p>
                    <p className="text-xs text-muted-foreground">
                      The connection dropped after your details were sent, so the account may already
                      exist. To avoid a duplicate, the form was not submitted again. Check first, or go
                      to sign in.
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" size="sm" onClick={() => void checkAccount()} disabled={busy}>
                    {phase === "checking" ? "Checking…" : "Check if my account exists"}
                  </Button>
                  <Button type="button" size="sm" variant="outline" asChild>
                    <Link to="/login" state={{ email: getValues("email") }}>
                      Go to sign in
                    </Link>
                  </Button>
                </div>
              </div>
            )}

            <Button type="submit" className="w-full" disabled={busy || ambiguous}>
              <UserPlus className="h-4 w-4" /> {submitLabel}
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
            Already have an account?{" "}
            <Link to="/login" className="font-medium text-foreground underline underline-offset-4">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
