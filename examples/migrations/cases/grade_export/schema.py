"""Shared v1/v2 grade export schema types and CSV wire helpers."""

from __future__ import annotations

import csv
from io import StringIO
from typing import Any

LegacyGradeRecord = dict[str, Any]
ExportRow = dict[str, Any]

CSV_COLUMNS = ("learner_ref", "points_earned", "points_possible")


def serialize_export_csv(rows: list[ExportRow]) -> str:
    """Serialize v2 export rows to CSV text."""
    buf = StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        earned = row.get("points_earned")
        writer.writerow(
            {
                "learner_ref": row["learner_ref"],
                "points_earned": "" if earned is None else str(earned),
                "points_possible": str(row["points_possible"]),
            }
        )
    return buf.getvalue()


def parse_export_csv(text: str) -> list[ExportRow]:
    """Parse CSV text back into v2 export rows."""
    rows: list[ExportRow] = []
    for raw in csv.DictReader(StringIO(text)):
        earned_text = raw["points_earned"].strip()
        earned = None if earned_text == "" else _parse_number(earned_text)
        rows.append(
            {
                "learner_ref": raw["learner_ref"],
                "points_earned": earned,
                "points_possible": _parse_number(raw["points_possible"]),
            }
        )
    return rows


def _parse_number(value: str) -> int | float:
    parsed = float(value)
    return int(parsed) if parsed.is_integer() else parsed
