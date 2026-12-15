import { createContext, useContext } from "react";

export interface AuthUser {
  id: string;
  email: string;
  fullName: string | null;
  role: string;
  tenantId: string;
  tenantName: string;
}

export type AuthStatus = "loading" | "authenticated" | "anonymous";

/** The user dashboard and the hidden admin portal have separate sessions. */
export type AuthArea = "user" | "admin";

export interface AuthContextValue {
  /** Which area this context view belongs to (from the current route). */
  area: AuthArea;
  status: AuthStatus;
  user: AuthUser | null;
  isAdmin: boolean;
  login: (email: string, password: string) => Promise<void>;
  loginWithGoogle: (credential: string) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
