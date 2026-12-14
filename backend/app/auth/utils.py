"""Small date/time helpers for authentication."""

from datetime import datetime, timezone


def as_utc(value: datetime | None) -> datetime | None:
    """Normalize a database timestamp to timezone-aware UTC.

    SQLite returns naive datetimes even for ``DateTime(timezone=True)``;
    PostgreSQL returns aware ones.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
