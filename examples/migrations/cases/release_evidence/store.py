"""Key formatting and normalization helpers for v2 release evidence."""

from __future__ import annotations

from typing import Any

EvidenceEntry = dict[str, Any]
EvidenceStore = dict[str, dict[str, Any]]


def revision_key(issue_id: str, commit: str) -> str:
    """Format the composite v2 store key for an issue revision."""
    return f"{issue_id}@{commit}"


def normalize_entry(entry: EvidenceEntry) -> dict[str, Any]:
    """Build a v2 evidence record payload from a v1 entry."""
    return {
        "issue_id": entry["issue_id"],
        "commit": entry["commit"],
        "status": "pass" if entry["passed"] else "fail",
    }
