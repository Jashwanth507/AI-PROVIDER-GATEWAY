from decimal import Decimal
from functools import lru_cache
import os
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL
from sqlalchemy.engine import make_url

# backend/ directory: app/core/config.py -> app/core -> app -> backend
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "AI Provider Gateway"
    app_env: str = "development"
    app_version: str = "0.1.0"
    debug: bool = False
    log_level: str = "INFO"
    # "text" (default, human-readable) or "json" (structured, one object
    # per line with request-correlation fields). Redaction applies either way.
    log_format: str = "text"

    # Inbound rate limiting (per-process fixed window; see
    # docs/step-11-reliability-monitoring.md for the single-process caveat).
    # A limit <= 0 disables that dimension.
    rate_limit_enabled: bool = True
    rate_limit_per_key_per_minute: int = 300
    rate_limit_per_user_per_minute: int = 300
    rate_limit_per_ip_per_minute: int = 600
    rate_limit_auth_per_minute: int = 60

    # Optional bearer token for the /metrics scraper (super-admin JWT also
    # accepted when unset). Never log this value.
    metrics_token: SecretStr = SecretStr("")

    # Alerting: webhook delivery only when a URL is configured; otherwise
    # alerts are logged (delivered=False) and never claimed as sent.
    alert_webhook_url: str = ""
    alert_delivery_attempts: int = 2
    alert_cooldown_seconds: int = 300
    alert_reconciliation_backlog_threshold: int = 100
    alert_stale_reservation_minutes: int = 30

    # Spend-warning header threshold (fraction of a configured cap) and
    # the low-balance alert threshold (wallet currency major units).
    spend_warning_ratio: float = 0.8
    wallet_low_balance_threshold: Decimal = Decimal("100")
    # Only trust X-Forwarded-For for client-IP decisions when a trusted
    # reverse proxy is in front of the app.
    trust_proxy_headers: bool = False

    # Emit Strict-Transport-Security only behind HTTPS deployments.
    security_hsts_enabled: bool = False

    # API
    api_v1_prefix: str = "/v1"
    max_request_body_bytes: int = 1_048_576

    # CORS: comma-separated exact origins, or "*" to allow all.
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    # Optional regex for additional origins (e.g. all Vercel previews):
    # https://ai-provider-gateway-.*\.vercel\.app
    cors_origin_regex: str = ""

    # Supabase PostgreSQL connection. Credentials are assembled into a
    # SQLAlchemy URL with URL.create(), which escapes special characters
    # safely. Never log database_url: it contains the password.
    db_host: str = ""
    db_port: int = 5432
    db_name: str = "postgres"
    db_user: str = ""
    db_password: str = ""
    db_sslmode: str = "require"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout: int = 30
    db_pool_recycle: int = 1800
    db_echo: bool = False

    # JWT authentication. There is deliberately no default secret: when it is
    # empty, auth endpoints fail closed. Generate one locally with:
    #   python -c "import secrets; print(secrets.token_urlsafe(64))"
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    # Refresh token (httpOnly cookie, rotated on every use, stored hashed).
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "apg_refresh"
    refresh_cookie_secure: bool = False  # set true behind HTTPS
    # Login lockout after repeated failures.
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    # Wallet credit for a new sign-up (INR). Default 0; set SIGNUP_CREDIT=10
    # in .env for the product onboarding experience.
    signup_credit: Decimal = Decimal("0")
    # Hard cap for max_completion_tokens on gateway requests.
    max_completion_tokens_cap: int = 4096
    # Reservation headroom multiplier over max_completion_tokens (+16 tokens).
    reservation_buffer: float = 1.5
    # Sell-price markup over provider cost when activating catalogue prices.
    pricing_markup: Decimal = Decimal("1.3")
    # Upstream provider balance card (admin): starting credit for the
    # "estimated" fallback and the low-balance alert threshold.
    top_billing_starting_credit: Decimal = Decimal("1000")
    provider_low_balance_threshold: Decimal = Decimal("100")
    # Public Google OAuth client id (ID-token flow; no client secret).
    # Empty disables "Sign in with Google".
    google_client_id: str = ""

    # Top Billing provider. The API key is a secret and is never logged.
    tb_api_key: SecretStr = SecretStr("")
    tb_base_url: str = "https://api.topbilling.in/v1"
    tb_connect_timeout_seconds: float = 5.0
    tb_read_timeout_seconds: float = 30.0

    # Provider selection (explicit until model/provider routing exists).
    default_provider: str = "top_billing"

    # Routing and provider health.
    routing_max_attempts: int = 3
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_recovery_seconds: float = 30.0
    default_max_completion_tokens: int = 1024

    # Gemini (only used when the adapter is selected; text-only, no streaming).
    gemini_api_key: SecretStr = SecretStr("")
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"

    # OpenAI
    openai_api_key: SecretStr = SecretStr("")
    openai_base_url: str = "https://api.openai.com/v1"

    # Razorpay payments (hosted checkout for wallet top-ups). Keys come
    # from the environment/secrets manager only; never commit real values.
    razorpay_key_id: str = ""
    razorpay_key_secret: SecretStr = SecretStr("")
    razorpay_webhook_secret: SecretStr = SecretStr("")
    payment_min_amount: Decimal = Decimal("1.00")
    payment_max_amount: Decimal = Decimal("100000.00")

    # Redis-backed distributed rate limiting (optional). When REDIS_URL is
    # set, limits are shared across processes via Redis fixed windows;
    # otherwise the in-memory per-process limiter is used (documented
    # single-process limitation). Password belongs in the URL via env.
    redis_url: str = ""
    rate_limit_store_failure_policy: str = "open"  # "open" | "closed"

    # Anthropic
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_base_url: str = "https://api.anthropic.com/v1"
    anthropic_version: str = "2023-06-01"

    @property
    def cors_origin_list(self) -> list[str]:
        origins = (origin.strip() for origin in self.cors_origins.split(","))
        return [origin for origin in origins if origin]

    @property
    def database_url(self) -> URL | None:
        """PostgreSQL connection URL, or None until credentials are complete.

        A full ``DATABASE_URL`` in the process environment (hosting platforms)
        takes precedence and may carry the Supabase pooler host plus
        ``?sslmode=require``. Otherwise the URL is assembled from DB_* parts,
        and stays None while DB_PASSWORD is empty.
        """
        override = os.getenv("DATABASE_URL", "").strip()
        if override:
            try:
                return make_url(override)
            except Exception:
                return None
        if not (self.db_host and self.db_user and self.db_password):
            return None

        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"sslmode": self.db_sslmode},
        )

    @property
    def database_configured(self) -> bool:
        return self.database_url is not None


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_startup_config(cfg: Settings) -> list[tuple[str, str]]:
    """Return (level, message) startup configuration problems.

    Messages never contain secret values. Non-fatal by design: the app
    starts degraded (as before) but operators see every problem clearly.
    """
    problems: list[tuple[str, str]] = []
    production = cfg.app_env.strip().lower() == "production"
    if not cfg.jwt_secret.get_secret_value():
        problems.append(
            ("error" if production else "warning",
             "JWT_SECRET is not configured; authentication endpoints will be unavailable")
        )
    elif len(cfg.jwt_secret.get_secret_value()) < 32:
        problems.append(
            ("error" if production else "warning",
             "JWT_SECRET must be at least 32 characters")
        )
    if not cfg.database_configured:
        problems.append(
            ("warning", "Database is not configured (DB_PASSWORD missing); database-backed features are disabled")
        )
    if not cfg.tb_api_key.get_secret_value():
        problems.append(
            ("error" if production else "warning",
             "TB_API_KEY is not configured; the unified gateway endpoint will fail")
        )
    if cfg.log_format.strip().lower() not in ("text", "json"):
        problems.append(
            ("error", "LOG_FORMAT must be 'text' or 'json'; falling back to text")
        )
    if production and "*" in cfg.cors_origin_list:
        problems.append(
            ("warning", "CORS_ORIGINS contains '*' in production; restrict to explicit frontend origins")
        )
    if production and cfg.db_sslmode.strip().lower() in {"disable", "allow", "prefer"}:
        problems.append(
            ("warning", "DB_SSLMODE should be 'require' in production")
        )
    if cfg.rate_limit_store_failure_policy.strip().lower() not in {"open", "closed"}:
        problems.append(
            ("error", "RATE_LIMIT_STORE_FAILURE_POLICY must be 'open' or 'closed'")
        )
    if not cfg.razorpay_key_secret.get_secret_value() or not cfg.razorpay_key_id:
        problems.append(
            ("warning", "Razorpay payments are not configured; wallet top-ups are unavailable")
        )
    return problems


settings = get_settings()
