import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";

import { apiRequest, setAuthToken, setRefreshHandler, type TokenResponse, type UserResponse } from "@/api/client";
import { ApiError } from "@/api/errors";
import {
  AuthContext,
  type AuthArea,
  type AuthUser,
} from "@/auth/auth-context";

/**
 * Two independent sessions:
 * - user dashboard  -> sessionStorage "apg.user_token"
 * - hidden admin    -> sessionStorage "apg.admin_token"
 *
 * The token is held in memory; sessionStorage is only a reload fallback. The
 * ambient API token is scoped to the area of the current route, so a user
 * session never authorizes admin pages and vice versa. Stale tokens are
 * validated with /auth/me on load and removed when invalid.
 */
const TOKEN_KEYS: Record<AuthArea, string> = {
  user: "apg.user_token",
  admin: "apg.admin_token",
};

interface Session {
  token: string;
  user: AuthUser;
}

function toAuthUser(raw: UserResponse): AuthUser {
  return {
    id: raw.id,
    email: raw.email,
    fullName: raw.full_name,
    role: raw.role,
    tenantId: raw.tenant.id,
    tenantName: raw.tenant.name,
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const location = useLocation();
  const area: AuthArea = location.pathname.startsWith("/admin") ? "admin" : "user";

  const [sessions, setSessions] = useState<Record<AuthArea, Session | null>>({
    user: null,
    admin: null,
  });
  const [restoring, setRestoring] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const restore = async () => {
      const next: Record<AuthArea, Session | null> = { user: null, admin: null };
      for (const areaKey of ["user", "admin"] as AuthArea[]) {
        const token = sessionStorage.getItem(TOKEN_KEYS[areaKey]);
        if (!token) continue;
        try {
          const me = await apiRequest<UserResponse>("/auth/me", { token });
          next[areaKey] = { token, user: toAuthUser(me) };
        } catch {
          // Stale/invalid stored session: clear it so it is never reused.
          sessionStorage.removeItem(TOKEN_KEYS[areaKey]);
        }
      }
      if (!cancelled) {
        setSessions(next);
        setRestoring(false);
      }
    };
    void restore();
    return () => {
      cancelled = true;
    };
  }, []);

  // Automatic access-token refresh: the refresh token stays in the HttpOnly
  // cookie; concurrent 401s share one refresh (single-flight in the client).
  useEffect(() => {
    setRefreshHandler(async () => {
      try {
        const refreshed = await apiRequest<TokenResponse>("/auth/refresh", {
          method: "POST",
          token: null,
        });
        sessionStorage.setItem(TOKEN_KEYS[area], refreshed.access_token);
        setSessions((previous) =>
          previous[area]
            ? { ...previous, [area]: { ...previous[area]!, token: refreshed.access_token } }
            : previous,
        );
        return refreshed.access_token;
      } catch {
        sessionStorage.removeItem(TOKEN_KEYS[area]);
        setSessions((previous) => ({ ...previous, [area]: null }));
        return null;
      }
    });
    return () => setRefreshHandler(null);
  }, [area]);

  const active = sessions[area];

  // Scope the ambient API token to the rendered area synchronously, so child
  // queries can never fire with the other area's credentials.
  setAuthToken(active?.token ?? null);

  const signIn = useCallback(
    async (target: AuthArea, email: string, password: string) => {
      const token = await apiRequest<TokenResponse>("/auth/login", {
        method: "POST",
        body: { email, password },
        token: null,
        timeoutMs: 30_000,
      });
      const me = await apiRequest<UserResponse>("/auth/me", {
        token: token.access_token,
        timeoutMs: 30_000,
      });
      if (target === "admin" && me.role !== "super_admin") {
        throw new ApiError("Not authorized: a super admin account is required.", {
          status: 403,
        });
      }
      sessionStorage.setItem(TOKEN_KEYS[target], token.access_token);
      setSessions((previous) => ({
        ...previous,
        [target]: { token: token.access_token, user: toAuthUser(me) },
      }));
    },
    [],
  );

  const signInWithGoogle = useCallback(
    async (target: AuthArea, credential: string) => {
      const token = await apiRequest<TokenResponse>("/auth/google", {
        method: "POST",
        body: { id_token: credential },
        token: null,
      });
      const me = await apiRequest<UserResponse>("/auth/me", { token: token.access_token });
      if (target === "admin" && me.role !== "super_admin") {
        throw new ApiError("Not authorized: a super admin account is required.", {
          status: 403,
        });
      }
      sessionStorage.setItem(TOKEN_KEYS[target], token.access_token);
      setSessions((previous) => ({
        ...previous,
        [target]: { token: token.access_token, user: toAuthUser(me) },
      }));
    },
    [],
  );

  const logout = useCallback(() => {
    sessionStorage.removeItem(TOKEN_KEYS[area]);
    setSessions((previous) => ({ ...previous, [area]: null }));
  }, [area]);

  const refreshUser = useCallback(async () => {
    const current = sessions[area];
    if (!current) return;
    const me = await apiRequest<UserResponse>("/auth/me", { token: current.token });
    setSessions((previous) => ({
      ...previous,
      [area]: { token: current.token, user: toAuthUser(me) },
    }));
  }, [area, sessions]);

  const value = useMemo(
    () => ({
      area,
      status: restoring ? ("loading" as const) : active ? ("authenticated" as const) : ("anonymous" as const),
      user: active?.user ?? null,
      isAdmin: active?.user.role === "super_admin",
      login: (email: string, password: string) => signIn(area, email, password),
      loginWithGoogle: (credential: string) => signInWithGoogle(area, credential),
      logout,
      refreshUser,
    }),
    [area, restoring, active, signIn, signInWithGoogle, logout, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
