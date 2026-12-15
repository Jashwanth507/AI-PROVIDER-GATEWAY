import type { ReactNode } from "react";
import { Link, Navigate, Outlet, useLocation } from "react-router-dom";
import { ShieldAlert } from "lucide-react";

import { useAuth } from "@/auth/auth-context";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

function FullPageLoader() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background" role="status" aria-label="Loading">
      <div className="w-full max-w-sm space-y-3 px-6">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-3/4" />
      </div>
    </div>
  );
}

function Forbidden() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-background px-6 text-center">
      <ShieldAlert className="h-10 w-10 text-destructive" aria-hidden />
      <div>
        <h1 className="text-xl font-semibold">Super admin access required</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Your account does not have permission to view this area.
        </p>
      </div>
      <Button asChild variant="outline">
        <Link to="/">Back to dashboard</Link>
      </Button>
    </div>
  );
}

/**
 * Auth + role gate. The admin portal redirects to its own /admin/login and
 * the user dashboard to /login. The backend enforces the same rules.
 */
export function ProtectedRoute({
  role,
  children,
}: {
  role?: "super_admin" | "developer";
  children?: ReactNode;
}) {
  const { status, user } = useAuth();
  const location = useLocation();
  const isAdminArea = location.pathname.startsWith("/admin");

  if (status === "loading") return <FullPageLoader />;
  if (status === "anonymous") {
    return (
      <Navigate
        to={isAdminArea ? "/admin/login" : "/login"}
        replace
        state={{ from: location.pathname }}
      />
    );
  }
  if (role && user?.role !== role) return <Forbidden />;

  return children ?? <Outlet />;
}
