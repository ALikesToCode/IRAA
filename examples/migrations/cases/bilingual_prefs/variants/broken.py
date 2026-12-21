"""Upgrade v1 user preference records into v2 override storage."""

from __future__ import annotations

from typing import Any

from ..catalog import SUPPORTED_LANGS


def migrate(record: dict[str, Any]) -> dict[str, Any]:
    """Convert a v1 preference record to v2 format."""
    default_lang = record["default_lang"]
    overrides: dict[str, str] = {}
    migrated: dict[str, Any] = {
        "user_id": record["user_id"],
        "default_lang": default_lang,
        "theme": record["theme"],
        "overrides": overrides,
    }
    for lang in SUPPORTED_LANGS:
        label = record.get(f"{lang}_label")
        if label is None:
            continue
        if lang == default_lang:
            overrides[lang] = label
        else:
            migrated[f"{lang}_label"] = label
    return migrated
