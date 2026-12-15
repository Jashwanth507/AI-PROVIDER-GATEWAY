import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type ApiKeyResponse = Schemas["ApiKeyResponse"];
export type ApiKeyCreatedResponse = Schemas["ApiKeyCreatedResponse"];
export type ApiKeyCreateRequest = Schemas["ApiKeyCreateRequest"];

export function useApiKeys() {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["api-keys"],
    queryFn: () => apiRequest<ApiKeyResponse[]>("/api-keys"),
    enabled: status === "authenticated",
  });
}

export function useCreateApiKey() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ApiKeyCreateRequest) =>
      apiRequest<ApiKeyCreatedResponse>("/api-keys", { method: "POST", body: payload }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["api-keys"] }),
  });
}

export function useRevokeApiKey() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (keyId: string) =>
      apiRequest<void>(`/api-keys/${keyId}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["api-keys"] }),
  });
}
