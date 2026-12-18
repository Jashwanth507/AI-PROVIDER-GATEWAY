import { isApiError, mapApiError } from "@/api/errors";

/** Login is safe to repeat, but the user decides when; nothing auto-retries. */
export function loginErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.status === 401) return "Incorrect email or password.";
    if (error.status === 0 && error.code === "timeout") {
      return "The server took too long to respond. Please try again.";
    }
    if (error.status === 0) return "Could not reach the server. Check your connection and try again.";
  }
  const mapped = mapApiError(error);
  return mapped.requestId ? `${mapped.message} (request ${mapped.requestId})` : mapped.message;
}
