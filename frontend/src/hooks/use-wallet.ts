import { useQuery } from "@tanstack/react-query";

import { apiRequest, type WalletOut } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

/** Wallet reads accept the dashboard JWT (and API keys for SDK clients). */
export function useWallet() {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["wallet"],
    queryFn: () => apiRequest<WalletOut>("/v1/wallet"),
    enabled: status === "authenticated",
    staleTime: 30_000,
  });
}
