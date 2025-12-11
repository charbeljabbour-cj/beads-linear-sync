"""Conflict resolution for Beads-Linear sync.

This module implements "last writer wins" conflict resolution based on timestamp comparison.
When both Beads and Linear have changes to the same issue, the most recently updated version
becomes the source of truth.
"""

from datetime import UTC, datetime
from typing import Any, Literal


class TimestampParseError(Exception):
    """Raised when a timestamp string cannot be parsed."""

    pass


def parse_iso8601_timestamp(timestamp_str: str | None) -> datetime:
    """Parse an ISO 8601 timestamp string to a timezone-aware datetime.

    Args:
        timestamp_str: ISO 8601 formatted timestamp string, or None

    Returns:
        Timezone-aware datetime object. If timestamp_str is None or empty,
        returns a very old timestamp (epoch) to treat as "never updated".

    Raises:
        TimestampParseError: If the timestamp string is invalid
    """
    if not timestamp_str:
        # Treat missing timestamps as epoch (very old)
        return datetime.fromtimestamp(0, tz=UTC)

    try:
        # Python 3.11+ supports fromisoformat with most ISO 8601 formats
        dt = datetime.fromisoformat(timestamp_str)

        # Ensure timezone-aware - if naive, assume UTC
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)

        return dt

    except (ValueError, TypeError) as e:
        raise TimestampParseError(f"Failed to parse timestamp '{timestamp_str}': {e}") from e


def resolve_conflict(
    beads_updated_at: str | datetime | None,
    linear_updated_at: str | datetime | None,
) -> Literal["beads", "linear"]:
    """Determine which source wins based on last-modified timestamp.

    Implements "last writer wins" strategy: the side with the most recent
    update timestamp becomes the source of truth.

    Args:
        beads_updated_at: Beads issue's updated_at timestamp (ISO 8601 string or datetime)
        linear_updated_at: Linear issue's updatedAt timestamp (ISO 8601 string or datetime)

    Returns:
        "beads" if Beads was updated more recently, "linear" if Linear was updated
        more recently. If timestamps are exactly equal, "beads" is returned (Beads wins ties).

    Raises:
        TimestampParseError: If either timestamp string is invalid

    Examples:
        >>> resolve_conflict("2024-01-01T12:00:00Z", "2024-01-01T11:00:00Z")
        'beads'
        >>> resolve_conflict("2024-01-01T10:00:00Z", "2024-01-01T11:00:00Z")
        'linear'
        >>> resolve_conflict(None, "2024-01-01T11:00:00Z")
        'linear'
        >>> resolve_conflict("2024-01-01T11:00:00Z", None)
        'beads'
        >>> resolve_conflict(None, None)
        'beads'
    """
    # Parse timestamps - handles both string and datetime inputs
    if isinstance(beads_updated_at, datetime):
        beads_dt = beads_updated_at
        if beads_dt.tzinfo is None:
            beads_dt = beads_dt.replace(tzinfo=UTC)
    else:
        beads_dt = parse_iso8601_timestamp(beads_updated_at)

    if isinstance(linear_updated_at, datetime):
        linear_dt = linear_updated_at
        if linear_dt.tzinfo is None:
            linear_dt = linear_dt.replace(tzinfo=UTC)
    else:
        linear_dt = parse_iso8601_timestamp(linear_updated_at)

    # Last writer wins - if equal, Beads wins (prefer local changes)
    if beads_dt >= linear_dt:
        return "beads"
    else:
        return "linear"


def get_conflict_info(
    beads_updated_at: str | datetime | None,
    linear_updated_at: str | datetime | None,
) -> dict[str, Any]:
    """Get detailed conflict resolution information for debugging/logging.

    Args:
        beads_updated_at: Beads issue's updated_at timestamp
        linear_updated_at: Linear issue's updatedAt timestamp

    Returns:
        Dictionary with parsed timestamps and resolution result

    Raises:
        TimestampParseError: If either timestamp string is invalid

    Example:
        >>> info = get_conflict_info("2024-01-01T12:00:00Z", "2024-01-01T11:00:00Z")
        >>> info["winner"]
        'beads'
        >>> info["beads_dt"]
        datetime.datetime(2024, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
    """
    # Parse timestamps
    if isinstance(beads_updated_at, datetime):
        beads_dt = beads_updated_at
        if beads_dt.tzinfo is None:
            beads_dt = beads_dt.replace(tzinfo=UTC)
    else:
        beads_dt = parse_iso8601_timestamp(beads_updated_at)

    if isinstance(linear_updated_at, datetime):
        linear_dt = linear_updated_at
        if linear_dt.tzinfo is None:
            linear_dt = linear_dt.replace(tzinfo=UTC)
    else:
        linear_dt = parse_iso8601_timestamp(linear_updated_at)

    winner = resolve_conflict(beads_updated_at, linear_updated_at)

    # Calculate time difference
    time_diff = abs((beads_dt - linear_dt).total_seconds())

    return {
        "beads_dt": beads_dt,
        "linear_dt": linear_dt,
        "winner": winner,
        "time_diff_seconds": time_diff,
        "is_tie": beads_dt == linear_dt,
    }
