import { useMutation } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export function useUpdateProfile() {
  const { refreshUser } = useAuth();
  return useMutation({
    mutationFn: (name: string) =>
      apiRequest<Schemas["UserResponse"]>("/auth/me", { method: "PATCH", body: { name } }),
    onSuccess: async () => {
      await refreshUser();
    },
  });
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (payload: { current_password: string; new_password: string }) =>
      apiRequest<{ detail: string }>("/auth/change-password", { method: "POST", body: payload }),
  });
}
