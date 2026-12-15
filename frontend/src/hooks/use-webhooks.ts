import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type TenantWebhook = Schemas["TenantWebhookOut"];
export type TenantWebhookCreated = Schemas["TenantWebhookCreatedOut"];

export function useTenantWebhooks() {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["tenant-webhooks"],
    queryFn: () => apiRequest<TenantWebhook[]>("/v1/webhooks"),
    enabled: status === "authenticated",
  });
}

export function useCreateTenantWebhook() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { url: string; events: string[] }) =>
      apiRequest<TenantWebhookCreated>("/v1/webhooks", { method: "POST", body: payload }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["tenant-webhooks"] }),
  });
}

export function useDeleteTenantWebhook() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (endpointId: string) =>
      apiRequest<void>(`/v1/webhooks/${endpointId}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["tenant-webhooks"] }),
  });
}
