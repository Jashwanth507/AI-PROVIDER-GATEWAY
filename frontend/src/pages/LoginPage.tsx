import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { useLocation, useNavigate, Link } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";
import { ArrowRight, KeyRound, ShieldCheck, Waypoints } from "lucide-react";

import { mapApiError } from "@/api/errors";
import { loadGoogleIdentity } from "@/lib/google-gis";
import { useAuth } from "@/auth/auth-context";
import { AppLogo } from "@/components/AppLogo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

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

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });

  useEffect(() => {
    if (status === "authenticated") {
      navigate(from ?? "/", { replace: true });
    }
  }, [status, from, navigate]);

  // Google Identity Services: render the official button when a client id
  // is configured. The ID token is exchanged with our backend for a JWT.
  useEffect(() => {
    if (!GOOGLE_CLIENT_ID) return;
    let cancelled = false;
    void loadGoogleIdentity().then((loaded) => {
      if (cancelled || !loaded || !window.google) return;
      window.google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: async (response) => {
          try {
            await loginWithGoogle(response.credential);
            toast.success("Signed in with Google");
          } catch (error) {
            const mapped = mapApiError(error);
            toast.error(mapped.title, { description: mapped.message });
          }
        },
      });
      window.google.accounts.id.renderButton(document.getElementById("google-signin-button"), {
        theme: "outline",
        size: "large",
        width: 320,
        text: "continue_with",
      });
    });
    return () => {
      cancelled = true;
    };
  }, [loginWithGoogle]);

  const onSubmit = handleSubmit(async (values) => {
    try {
      await login(values.email, values.password);
      toast.success("Signed in");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, {
        description: mapped.requestId
          ? `${mapped.message} (request ${mapped.requestId})`
          : mapped.message,
      });
    }
  });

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
          <h1 className="text-3xl font-semibold leading-tight">
            One API for every AI provider.
          </h1>
          <p className="text-sm text-primary-foreground/70">
            Route, meter and bill model calls across providers with a prepaid wallet,
            spend controls and full request visibility.
          </p>
          <ul className="space-y-3 text-sm text-primary-foreground/80">
            <li className="flex items-center gap-2">
              <KeyRound className="h-4 w-4" aria-hidden /> API-key management with scopes, expiry and IP allowlists
            </li>
            <li className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4" aria-hidden /> Tenant-isolated dashboards with role-based admin access
            </li>
            <li className="flex items-center gap-2">
              <ArrowRight className="h-4 w-4" aria-hidden /> Streaming playground for Chat, Responses and Messages APIs
            </li>
          </ul>
        </div>
        <p className="text-xs text-primary-foreground/50">
          Prepaid billing · reconciliation · observability
        </p>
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
              <p className="text-sm text-muted-foreground">
                Use your gateway account to access the dashboard.
              </p>
            </div>
            {message && (
              <p className="rounded-md border border-success/40 bg-success/10 p-2.5 text-sm text-success" role="status">
                {message}
              </p>
            )}
            <form onSubmit={onSubmit} className="space-y-4" noValidate>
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
                <Input
                  id="password"
                  type="password"
                  autoComplete="current-password"
                  placeholder="••••••••"
                  aria-invalid={Boolean(errors.password)}
                  aria-describedby={errors.password ? "password-error" : undefined}
                  {...register("password")}
                />
                {errors.password && (
                  <p id="password-error" className="text-xs text-destructive" role="alert">
                    {errors.password.message}
                  </p>
                )}
              </div>
              <Button type="submit" className="w-full" disabled={isSubmitting}>
                {isSubmitting ? "Signing in…" : "Sign in"}
              </Button>
            </form>
            {GOOGLE_CLIENT_ID && (
              <>
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <div className="h-px flex-1 bg-border" />
                  or
                  <div className="h-px flex-1 bg-border" />
                </div>
                <div id="google-signin-button" className="flex justify-center" />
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
