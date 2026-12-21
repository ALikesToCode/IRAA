"""Release close-gate checking migrated verification evidence."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .store import EvidenceEntry, EvidenceStore, revision_key

Migrator = Callable[[list[EvidenceEntry]], EvidenceStore]


def can_close(store: EvidenceStore, issue_id: str, commit: str) -> bool:
    """Return True when the evidence store records a passing verification for the target."""
    record = store.get(revision_key(issue_id, commit))
    if record is None:
        record = store.get(issue_id)
    return bool(record is not None and record.get("status") == "pass")


def evaluate_release_gate(
    evidence: list[EvidenceEntry],
    queries: list[dict[str, str]],
    migrate: Migrator,
) -> dict[str, Any]:
    """Migrate evidence records and evaluate close eligibility for each (issue_id, commit)."""
    store = migrate(evidence)
    results = [
        {
            "issue_id": q["issue_id"],
            "commit": q["commit"],
            "can_close": can_close(store, q["issue_id"], q["commit"]),
        }
        for q in queries
    ]
    return {"results": results}
