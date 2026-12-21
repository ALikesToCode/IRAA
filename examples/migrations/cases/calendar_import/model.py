"""Canonical v2 calendar item helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

LegacyCalendarItem = dict[str, Any]
CalendarItemV2 = dict[str, Any]


def to_utc_iso(timestamp: str) -> str:
    """Normalize an ISO-8601 timestamp string to UTC ISO format."""
    normalized = timestamp[:-1] + "+00:00" if timestamp.endswith("Z") else timestamp
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        raise ValueError(f"Timestamp must include a timezone offset: {timestamp!r}")
    return dt.astimezone(timezone.utc).isoformat()
