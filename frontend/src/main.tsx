import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { Toaster } from "sonner";

import App from "@/App";
import { isApiError } from "@/api/errors";
import { AuthProvider } from "@/auth/AuthProvider";
import { ApiKeyProvider } from "@/auth/ApiKeyProvider";
import { ThemeProvider } from "@/theme/ThemeProvider";

import "@/index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 15_000,
      retry: (failureCount, error) => {
        // Retry only transient server/network failures, never auth/limit errors.
        if (isApiError(error) && (error.status >= 500 || error.status === 0)) {
          return failureCount < 2;
        }
        return false;
      },
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <ApiKeyProvider>
            <BrowserRouter>
              <App />
              <Toaster richColors closeButton position="top-right" />
            </BrowserRouter>
          </ApiKeyProvider>
        </AuthProvider>
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
);
