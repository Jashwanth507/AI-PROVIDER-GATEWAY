import { useQuery } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type WalletTransactionList = Schemas["WalletTransactionList"];

/** Wallet reads accept the dashboard JWT (and API keys for SDK clients). */
export function useTransactions(limit = 100, offset = 0) {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["wallet-transactions", limit, offset],
    queryFn: () =>
      apiRequest<WalletTransactionList>(
        `/v1/wallet/transactions?limit=${limit}&offset=${offset}`,
      ),
    enabled: status === "authenticated",
    staleTime: 15_000,
  });
}

export function useReservations(limit = 50, offset = 0) {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["wallet-reservations", limit, offset],
    queryFn: () =>
      apiRequest<WalletTransactionList>(
        `/v1/wallet/reservations?limit=${limit}&offset=${offset}`,
      ),
    enabled: status === "authenticated",
    staleTime: 15_000,
  });
}
