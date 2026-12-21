"""Upgrade v1 grade records to the v2 grade export schema."""

from __future__ import annotations

from typing import Any


def migrate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert v1 grade records into v2 export rows."""
    exported: list[dict[str, Any]] = []
    for record in records:
        raw_score = record.get("raw_score")
        row: dict[str, Any] = {
            "learner_ref": record["student_id"],
            "points_possible": record["max_score"],
        }
        if raw_score is not None:
            row["points_earned"] = raw_score
        else:
            row["points_earned"] = None
        exported.append(row)
    return exported
