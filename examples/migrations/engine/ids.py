"""Deterministic opaque prompt identifiers and presentation ordering."""

from __future__ import annotations

from hashlib import sha256

from .types import VALID_VARIANTS, Variant

DEFAULT_SEED = "iraa-dev-v1"


def make_prompt_id(case_id: str, variant: Variant, seed: str = DEFAULT_SEED) -> str:
    """Return a deterministic opaque ID that reveals neither case nor variant."""
    if variant not in VALID_VARIANTS:
        raise ValueError(f"Unknown variant: {variant!r}")
    digest = sha256(f"{seed}|{case_id}|{variant}".encode("utf-8")).hexdigest()
    return f"mig-{digest[:10]}"


def prompt_sort_key(prompt_id: str, seed: str = DEFAULT_SEED) -> str:
    """Deterministic pseudorandom presentation order independent of case/variant order."""
    return sha256(f"order|{seed}|{prompt_id}".encode("utf-8")).hexdigest()


def build_key_map(
    case_ids: list[str],
    seed: str = DEFAULT_SEED,
) -> dict[str, tuple[str, Variant]]:
    """Map every deterministic prompt_id back to (case_id, variant)."""
    mapping: dict[str, tuple[str, Variant]] = {}
    for case_id in case_ids:
        for variant in VALID_VARIANTS:
            pid = make_prompt_id(case_id, variant, seed=seed)
            if pid in mapping:
                raise RuntimeError(f"Prompt ID collision for {pid}")
            mapping[pid] = (case_id, variant)
    return mapping
