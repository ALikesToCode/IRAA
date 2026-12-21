"""Replacement calendar importer converting v1 items to v2 records."""

from __future__ import annotations

from ..model import CalendarItemV2, LegacyCalendarItem, to_utc_iso


def migrate(raw_item: LegacyCalendarItem) -> CalendarItemV2:
    """Import a legacy calendar item into the v2 representation."""
    if raw_item.get("all_day"):
        start_date = raw_item["date"]
        end_date = raw_item.get("end_date") or start_date
        return {
            "uid": raw_item["uid"],
            "title": raw_item["title"],
            "kind": "all_day",
            "start_date": start_date,
            "end_date": end_date,
        }

    return {
        "uid": raw_item["uid"],
        "title": raw_item["title"],
        "kind": "timed",
        "start_utc": to_utc_iso(raw_item["start"]),
        "end_utc": to_utc_iso(raw_item["end"]),
    }
