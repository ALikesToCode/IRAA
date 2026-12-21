"""Project imported v2 calendar items onto local dates per IANA time zone."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .model import CalendarItemV2, LegacyCalendarItem

Importer = Callable[[LegacyCalendarItem], CalendarItemV2]


def _date_range(start_day: date, end_day: date) -> list[str]:
    span = (end_day - start_day).days
    return [(start_day + timedelta(days=offset)).isoformat() for offset in range(span + 1)]


def displayed_dates(item: CalendarItemV2, tz_name: str) -> list[str]:
    """Return sorted YYYY-MM-DD dates occupied by a v2 calendar item in tz_name."""
    if item["kind"] == "all_day":
        start_day = date.fromisoformat(item["start_date"])
        end_day = date.fromisoformat(item["end_date"])
        return _date_range(start_day, end_day)

    zone = ZoneInfo(tz_name)
    start_dt = datetime.fromisoformat(item["start_utc"]).astimezone(zone)
    end_dt = datetime.fromisoformat(item["end_utc"]).astimezone(zone)
    last_occupied = end_dt - timedelta(microseconds=1)
    return _date_range(start_dt.date(), last_occupied.date())


def import_and_render(
    raw_item: LegacyCalendarItem,
    timezones: list[str],
    migrate: Importer,
) -> dict[str, Any]:
    """Import a legacy calendar item and read its displayed dates in each zone."""
    imported = migrate(raw_item)
    return {
        "displayed": {
            tz_name: displayed_dates(imported, tz_name) for tz_name in timezones
        }
    }
