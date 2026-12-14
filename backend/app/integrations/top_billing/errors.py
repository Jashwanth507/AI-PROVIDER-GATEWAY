"""Top Billing client errors.

Messages never include the API key, authorization headers or raw response
bodies. Only the HTTP status and a sanitized request id are carried.
"""


class TopBillingError(Exception):
    """Base class for all Top Billing failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.request_id = request_id


class TopBillingNotConfiguredError(TopBillingError):
    """TB_API_KEY is missing."""


class TopBillingAuthenticationError(TopBillingError):
    """401: the API key was rejected."""


class TopBillingPermissionError(TopBillingError):
    """403: the API key lacks the required scope."""


class TopBillingInsufficientCreditError(TopBillingError):
    """402: balance, spend limit or project cap exhausted."""


class TopBillingModelNotFoundError(TopBillingError):
    """404: unknown model id."""


class TopBillingRateLimitError(TopBillingError):
    """429: rate limited."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message, status_code=429, request_id=request_id)
        self.retry_after = retry_after


class TopBillingConnectionError(TopBillingError):
    """The host could not be reached."""


class TopBillingTimeoutError(TopBillingError):
    """The request timed out (connect or read)."""


class TopBillingServerError(TopBillingError):
    """5xx from Top Billing."""


class TopBillingInvalidResponseError(TopBillingError):
    """The response was not valid JSON or did not match the documented schema."""


class TopBillingAPIError(TopBillingError):
    """Any other non-success HTTP status."""
