"""Upgrade v1 user preference records into v2 override storage."""

from __future__ import annotations

from typing import Any

from ..catalog import SUPPORTED_LANGS


def migrate(record: dict[str, Any]) -> dict[str, Any]:
    """Convert a v1 preference record to v2 format."""
    overrides: dict[str, str] = {}
    for lang in SUPPORTED_LANGS:
        label = record.get(f"{lang}_label")
        if label is not None:
            overrides[lang] = label
    return {
        "user_id": record["user_id"],
        "default_lang": record["default_lang"],
        "theme": record["theme"],
        "overrides": overrides,
    }
