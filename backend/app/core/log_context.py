"""Per-request log correlation context (contextvars).

Set by middleware/gateway handlers; read by the logging formatter.
Values are identifiers only — never secrets or request bodies.
"""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar(
    "gateway_request_id", default=None
)
service_var: ContextVar[str | None] = ContextVar("service", default=None)
environment_var: ContextVar[str | None] = ContextVar("environment", default=None)
tenant_id_var: ContextVar[str | None] = ContextVar("tenant_id", default=None)
provider_var: ContextVar[str | None] = ContextVar("provider", default=None)
model_var: ContextVar[str | None] = ContextVar("model", default=None)
client_ip_var: ContextVar[str | None] = ContextVar("client_ip", default=None)
forwarded_for_var: ContextVar[str | None] = ContextVar(
    "forwarded_for", default=None
)
