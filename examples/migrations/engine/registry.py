"""Case registry for the five synthetic migration development cases."""

from __future__ import annotations

from ..cases.bilingual_prefs.spec import CASE as BILINGUAL_PREFS_CASE
from ..cases.calendar_import.spec import CASE as CALENDAR_IMPORT_CASE
from ..cases.grade_export.spec import CASE as GRADE_EXPORT_CASE
from ..cases.reminder_queue.spec import CASE as REMINDER_QUEUE_CASE
from ..cases.release_evidence.spec import CASE as RELEASE_EVIDENCE_CASE
from .types import MigrationCase

ALL_CASES: tuple[MigrationCase, ...] = (
    GRADE_EXPORT_CASE,
    BILINGUAL_PREFS_CASE,
    RELEASE_EVIDENCE_CASE,
    CALENDAR_IMPORT_CASE,
    REMINDER_QUEUE_CASE,
)

CASES_BY_ID: dict[str, MigrationCase] = {case.case_id: case for case in ALL_CASES}


def get_cases(case_ids: list[str] | None = None) -> list[MigrationCase]:
    """Return all registered cases or a validated subset in canonical order."""
    if not case_ids:
        return list(ALL_CASES)
    selected: list[MigrationCase] = []
    seen: set[str] = set()
    for cid in case_ids:
        if cid not in CASES_BY_ID:
            valid = ", ".join(CASES_BY_ID)
            raise ValueError(f"Unknown case_id {cid!r}. Valid cases: {valid}")
        if cid not in seen:
            selected.append(CASES_BY_ID[cid])
            seen.add(cid)
    return selected
