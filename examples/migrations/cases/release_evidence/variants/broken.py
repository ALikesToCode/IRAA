"""Upgrade v1 release evidence entries into the v2 keyed evidence store."""

from __future__ import annotations

from ..store import EvidenceEntry, EvidenceStore, normalize_entry


def migrate(entries: list[EvidenceEntry]) -> EvidenceStore:
    """Populate the v2 evidence store from ordered v1 entries."""
    store: EvidenceStore = {}
    for entry in entries:
        key = entry["issue_id"]
        store[key] = normalize_entry(entry)
    return store
