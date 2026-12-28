"""How values are written in the API's JSON."""

from datetime import UTC, datetime


def wire_time(time: datetime | None) -> str | None:
    """UTC, in whole seconds: Swift's iso8601 decoding refuses fractions of a second."""
    return time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if time else None
