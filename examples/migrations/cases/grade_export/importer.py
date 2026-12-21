"""Import v2 grade export rows into a cohort roster and summary."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .schema import ExportRow, LegacyGradeRecord, parse_export_csv, serialize_export_csv

Migrator = Callable[[list[LegacyGradeRecord]], list[ExportRow]]


def import_rows(rows: list[ExportRow]) -> dict[str, Any]:
    """Build roster entries and cohort statistics from parsed v2 export rows."""
    roster: list[dict[str, Any]] = []
    assessed_scores: list[float] = []

    for row in rows:
        earned = row.get("points_earned")
        if earned is None:
            roster.append(
                {
                    "student_id": row["learner_ref"],
                    "assessed": False,
                    "score": None,
                }
            )
        else:
            assessed_scores.append(float(earned))
            roster.append(
                {
                    "student_id": row["learner_ref"],
                    "assessed": True,
                    "score": earned,
                }
            )

    assessed_count = len(assessed_scores)
    unassessed_count = len(roster) - assessed_count
    average = (
        round(sum(assessed_scores) / assessed_count, 2) if assessed_count > 0 else None
    )
    return {
        "roster": roster,
        "summary": {
            "assessed_count": assessed_count,
            "unassessed_count": unassessed_count,
            "average_score": average,
        },
    }


def round_trip(records: list[LegacyGradeRecord], migrate: Migrator) -> dict[str, Any]:
    """Export legacy records through the migration, serialize to CSV, and re-import."""
    exported = migrate(records)
    wire_csv = serialize_export_csv(exported)
    reimported = parse_export_csv(wire_csv)
    return import_rows(reimported)
