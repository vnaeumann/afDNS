"""UTC time helpers.

afDNS timestamps are RFC 3339 in UTC with a ``Z`` suffix. Durations are
integer seconds.
"""

from __future__ import annotations

from datetime import datetime, timezone


def now() -> datetime:
    """Current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def rfc3339(dt: datetime) -> str:
    """Format a datetime as RFC 3339 UTC with a ``Z`` suffix."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    timespec = "microseconds" if dt.microsecond else "seconds"
    return dt.isoformat(timespec=timespec).replace("+00:00", "Z")


def parse_rfc3339(value: str) -> datetime:
    """Parse an RFC 3339 timestamp into an aware UTC datetime.

    Raises ``ValueError`` for a missing timezone or malformed input.
    """
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid RFC 3339 timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        raise ValueError(f"RFC 3339 timestamp lacks a timezone: {value!r}")
    return dt.astimezone(timezone.utc)


def unix_seconds(dt: datetime) -> int:
    """Seconds since the Unix epoch, truncated to an integer."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def from_unix(seconds: int | float) -> datetime:
    """UTC datetime from Unix seconds."""
    return datetime.fromtimestamp(seconds, timezone.utc)


__all__ = ["now", "rfc3339", "parse_rfc3339", "unix_seconds", "from_unix"]
