"""Drift guard for the environment template.

`backend/.env.example` must document every Settings field (so a fresh
deployment can configure everything) and must never contain real
infrastructure identifiers or secret values.
"""

from pathlib import Path

from app.core.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"


def _text() -> str:
    return ENV_EXAMPLE.read_text(encoding="utf-8")


def test_env_example_documents_every_setting() -> None:
    text = _text()
    missing = [
        name
        for name in Settings.model_fields
        if f"{name.upper()}=" not in text
    ]
    assert not missing, f"settings missing from .env.example: {missing}"


def test_env_example_uses_placeholders_for_infrastructure() -> None:
    text = _text()
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("DB_HOST=", "DB_USER=")):
            value = stripped.split("=", 1)[1]
            assert "<" in value or "example" in value.lower(), (
                f"non-placeholder infrastructure value in .env.example: {stripped.split('=')[0]}"
            )


def test_env_example_has_no_secret_values() -> None:
    text = _text()
    secret_vars = (
        "DB_PASSWORD",
        "JWT_SECRET",
        "TB_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "RAZORPAY_KEY_SECRET",
        "RAZORPAY_WEBHOOK_SECRET",
        "METRICS_TOKEN",
        "ALERT_WEBHOOK_URL",
        "REDIS_URL",
    )
    for line in text.splitlines():
        stripped = line.strip()
        for var in secret_vars:
            if stripped.startswith(f"{var}="):
                assert stripped == f"{var}=", f"{var} must be empty in .env.example"


def test_dockerfile_runs_as_non_root() -> None:
    dockerfile = (ENV_EXAMPLE.parent / "Dockerfile").read_text(encoding="utf-8")
    user_lines = [
        line.strip()
        for line in dockerfile.splitlines()
        if line.strip().upper().startswith("USER ")
    ]
    assert user_lines, "Dockerfile has no USER directive (container would run as root)"
    assert user_lines[-1].upper() != "USER ROOT"
