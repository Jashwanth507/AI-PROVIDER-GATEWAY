"""Provider-level errors, independent of any specific vendor."""


class ProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        upstream_request_id: str | None = None,
        retry_after: str | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.upstream_request_id = upstream_request_id
        self.retry_after = retry_after
        self.code = code


class ProviderNotConfigured(ProviderError):
    """Credentials or configuration are missing."""


class ProviderAuthenticationError(ProviderError):
    """The upstream rejected the server-side credential or scope."""


class ProviderRateLimitError(ProviderError):
    """The upstream rate limited the request."""


class ProviderTimeoutError(ProviderError):
    """The upstream did not answer in time."""


class ProviderUnavailableError(ProviderError):
    """The upstream is unreachable, errored, or out of credit."""


class ProviderInvalidRequest(ProviderError):
    """The provider rejected the request as invalid/unsupported."""


class ProviderModelNotFound(ProviderError):
    """The requested model does not exist at the provider."""


class ProviderResponseError(ProviderError):
    """The provider response was malformed or could not be validated."""
