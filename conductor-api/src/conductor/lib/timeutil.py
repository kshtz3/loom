"""Time and identifier helpers."""
import secrets
from datetime import datetime, timezone


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    """Treat naive datetimes (from SQLite) as UTC."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def iso(value: datetime | None) -> str | None:
    """ISO-8601 string or None."""
    value = aware(value)
    return value.isoformat() if value else None


def new_id(prefix: str) -> str:
    """Short random identifier with a type prefix."""
    return f"{prefix}_{secrets.token_hex(5)}"
