/**
 * API error type + user-facing error mapping.
 *
 * Every failure from the API client becomes an `ApiError` carrying the HTTP
 * status, machine code and the gateway request id, which the UI shows in
 * toasts so users can quote it in support requests.
 */

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly requestId?: string;
  readonly retryAfterSeconds?: number;
  readonly details?: unknown;
  /** Field the server blamed for a validation error, e.g. "password". */
  readonly param?: string;

  constructor(
    message: string,
    options: {
      status: number;
      code?: string;
      requestId?: string;
      retryAfterSeconds?: number;
      details?: unknown;
      param?: string;
    },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.requestId = options.requestId;
    this.retryAfterSeconds = options.retryAfterSeconds;
    this.details = options.details;
    this.param = options.param;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export type ErrorAction = "logout" | "topup" | "retry" | "back" | "contact";

export interface MappedError {
  title: string;
  message: string;
  action?: ErrorAction;
  requestId?: string;
  retryAfterSeconds?: number;
}

export function mapApiError(error: unknown): MappedError {
  if (!isApiError(error)) {
    return {
      title: "Something went wrong",
      message: "An unexpected error occurred. Please try again.",
      action: "retry",
    };
  }

  const requestId = error.requestId;
  switch (error.status) {
    case 0:
      if (error.code === "timeout") {
        return {
          title: "Request timed out",
          message: "The server took too long to respond. Please retry.",
          action: "retry",
          requestId,
        };
      }
      return {
        title: "Network error",
        message: "Could not reach the API. Check your connection and retry.",
        action: "retry",
        requestId,
      };
    case 401:
      return {
        title: "Session expired",
        message: "Please sign in again.",
        action: "logout",
        requestId,
      };
    case 402:
      return {
        title: "Insufficient balance",
        message:
          error.code === "spend_limit_reached"
            ? "You reached your spend limit. Adjust the limit or top up your wallet."
            : "Your wallet balance is too low for this request. Top up to continue.",
        action: "topup",
        requestId,
      };
    case 403:
      return {
        title: "Access denied",
        message:
          error.code === "ip_not_allowed"
            ? "This IP address is not allowed for your API key."
            : "You do not have permission to perform this action.",
        requestId,
      };
    case 404:
      return {
        title: "Not found",
        message: "The requested resource does not exist or is not visible to your account.",
        requestId,
      };
    case 409:
      return {
        title: "Conflict",
        message: error.message || "The request conflicts with the current state.",
        requestId,
      };
    case 422:
      return {
        title: "Invalid input",
        message: error.message || "Please check the submitted fields and try again.",
        requestId,
      };
    case 429: {
      const retryAfter = error.retryAfterSeconds ?? 30;
      return {
        title: "Too many requests",
        message: `Rate limit reached. Retry in ${retryAfter}s.`,
        action: "retry",
        retryAfterSeconds: retryAfter,
        requestId,
      };
    }
    default:
      if (error.status >= 500) {
        return {
          title: "Server error",
          message: requestId
            ? `The service had a problem processing the request. Please retry. Reference: ${requestId}`
            : "The service had a problem processing the request. Please retry.",
          action: "retry",
          requestId,
        };
      }
      return {
        title: "Request failed",
        message: error.message || "The request could not be completed.",
        requestId,
      };
  }
}
