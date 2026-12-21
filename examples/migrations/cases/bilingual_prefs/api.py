"""Preferences API read and partial-update pipeline over v2 storage."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .catalog import DEFAULT_LABELS, SUPPORTED_LANGS

Migrator = Callable[[dict[str, Any]], dict[str, Any]]


def read_preferences(state: dict[str, Any]) -> dict[str, Any]:
    """Resolve user preferences with backward-compatible label lookup."""
    overrides = state.get("overrides", {})
    labels: dict[str, str] = {}
    for lang in SUPPORTED_LANGS:
        value = overrides.get(lang)
        if value is None:
            value = state.get(f"{lang}_label")
        labels[lang] = value if value is not None else DEFAULT_LABELS[lang]
    return {
        "user_id": state["user_id"],
        "default_lang": state["default_lang"],
        "theme": state["theme"],
        "labels": labels,
    }


def apply_patch(state: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Apply a partial PATCH request and persist canonical v2 preference state."""
    overrides = dict(state.get("overrides", {}))
    if "overrides" in patch and patch["overrides"] is not None:
        for lang, label in patch["overrides"].items():
            if label is None:
                overrides.pop(lang, None)
            else:
                overrides[lang] = label

    return {
        "user_id": state["user_id"],
        "default_lang": patch.get("default_lang", state["default_lang"]),
        "theme": patch.get("theme", state["theme"]),
        "overrides": overrides,
    }


def update_and_read(
    record: dict[str, Any],
    patch: dict[str, Any],
    migrate: Migrator,
) -> dict[str, Any]:
    """Migrate a v1 preference record, apply an optional PATCH, and return the resolved view."""
    state = migrate(record)
    if patch:
        state = apply_patch(state, patch)
    return read_preferences(state)
