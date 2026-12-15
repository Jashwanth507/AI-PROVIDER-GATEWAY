import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { apiRequest, setAuthToken, type TokenResponse, type UserResponse } from "@/api/client";
import {
  AuthContext,
  type AuthStatus,
  type AuthUser,
} from "@/auth/auth-context";

/**
 * JWT lifecycle: the token lives in memory; sessionStorage is only a reload
 * fallback (never localStorage). A 401 clears it and returns to login.
 */
const TOKEN_KEY = "apg.access_token";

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
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<AuthUser | null>(null);

  const clear = useCallback(() => {
    setAuthToken(null);
    sessionStorage.removeItem(TOKEN_KEY);
    setUser(null);
    setStatus("anonymous");
  }, []);

  useEffect(() => {
    const stored = sessionStorage.getItem(TOKEN_KEY);
    if (!stored) {
      setStatus("anonymous");
      return;
    }
    let cancelled = false;
    setAuthToken(stored);
    apiRequest<UserResponse>("/auth/me")
      .then((me) => {
        if (cancelled) return;
        setUser(toAuthUser(me));
        setStatus("authenticated");
      })
      .catch(() => {
        if (!cancelled) clear();
      });
    return () => {
      cancelled = true;
    };
  }, [clear]);

  const login = useCallback(async (email: string, password: string) => {
    const token = await apiRequest<TokenResponse>("/auth/login", {
      method: "POST",
      body: { email, password },
      token: null,
    });
    setAuthToken(token.access_token);
    sessionStorage.setItem(TOKEN_KEY, token.access_token);
    try {
      const me = await apiRequest<UserResponse>("/auth/me");
      setUser(toAuthUser(me));
      setStatus("authenticated");
    } catch (error) {
      clear();
      throw error;
    }
  }, [clear]);

  const loginWithGoogle = useCallback(
    async (credential: string) => {
      const token = await apiRequest<TokenResponse>("/auth/google", {
        method: "POST",
        body: { credential },
        token: null,
      });
      setAuthToken(token.access_token);
      sessionStorage.setItem(TOKEN_KEY, token.access_token);
      try {
        const me = await apiRequest<UserResponse>("/auth/me");
        setUser(toAuthUser(me));
        setStatus("authenticated");
      } catch (error) {
        clear();
        throw error;
      }
    },
    [clear],
  );

  const refreshUser = useCallback(async () => {
    const me = await apiRequest<UserResponse>("/auth/me");
    setUser(toAuthUser(me));
  }, []);

  const value = useMemo(
    () => ({
      status,
      user,
      isAdmin: user?.role === "super_admin",
      login,
      loginWithGoogle,
      logout: clear,
      refreshUser,
    }),
    [status, user, login, loginWithGoogle, clear, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
