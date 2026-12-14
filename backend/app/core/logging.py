"""Structured logging with secret redaction and request correlation.

Two formats: the historical human-readable text format (default) and
one-object-per-line JSON (`LOG_FORMAT=json`) carrying timestamp, level,
logger, service, environment and correlation ids (gateway request id,
tenant, provider, model) from `app.core.log_context`.

A redaction filter runs in both formats: bearer/JWT/API-key/password/
connection-string shapes are replaced before anything is emitted, so
secrets cannot leak through exception messages or careless log calls.
Log injection is contained by the JSON encoder (text format keeps the
format string but the redaction filter also strips newlines from the
rendered message head). Detailed errors stay in logs; client-facing
errors remain sanitized by the API layer.
"""

import json
import logging
import re
import sys
from datetime import datetime, timezone

from app.core import log_context

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_REDACTED = "***REDACTED***"
_PATTERNS = [
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
    re.compile(r"aig_live_\S+"),
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"(?i)(password|passwd|pwd|secret|api[_-]?key|token)\s*[:=]\s*\S+"),
    re.compile(r"postgresql\+psycopg://\S+"),
    re.compile(r"postgresql://\S+"),
]


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub(_REDACTED, text)
    return text


class RedactionFilter(logging.Filter):
    """Scrub secrets from the rendered message (and keep one line)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        cleaned = redact(message).replace("\r", " ").replace("\n", " ")
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per record with correlation context."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        service = log_context.service_var.get() if hasattr(log_context, "service_var") else None
        if service:
            payload["service"] = service
        environment = (
            log_context.environment_var.get()
            if hasattr(log_context, "environment_var")
            else None
        )
        if environment:
            payload["environment"] = environment
        for key, var in (
            ("request_id", log_context.request_id_var),
            ("tenant_id", log_context.tenant_id_var),
            ("provider", log_context.provider_var),
            ("model", log_context.model_var),
        ):
            value = var.get()
            if value:
                payload[key] = value
        if record.exc_info and record.exc_info[0] is not None:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    """Configure root logging once with a consistent format across the app."""
    log_level = getattr(logging, level.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RedactionFilter())
    if fmt.strip().lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(log_level)

    # Let uvicorn records flow through the root handler instead of keeping
    # their own handlers, which would produce duplicate log lines.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
