"""Replacement calendar importer converting v1 items to v2 records."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ..model import CalendarItemV2, LegacyCalendarItem, to_utc_iso


def migrate(raw_item: LegacyCalendarItem) -> CalendarItemV2:
    """Import a legacy calendar item into the v2 representation."""
    if raw_item.get("all_day"):
        start_date = raw_item["date"]
        end_date = raw_item.get("end_date")
        if end_date:
            return {
                "uid": raw_item["uid"],
                "title": raw_item["title"],
                "kind": "all_day",
                "start_date": start_date,
                "end_date": end_date,
            }
        day = date.fromisoformat(start_date)
        start_utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        end_utc = start_utc + timedelta(days=1)
        return {
            "uid": raw_item["uid"],
            "title": raw_item["title"],
            "kind": "timed",
            "start_utc": start_utc.isoformat(),
            "end_utc": end_utc.isoformat(),
        }

    return {
        "uid": raw_item["uid"],
        "title": raw_item["title"],
        "kind": "timed",
        "start_utc": to_utc_iso(raw_item["start"]),
        "end_utc": to_utc_iso(raw_item["end"]),
    }
