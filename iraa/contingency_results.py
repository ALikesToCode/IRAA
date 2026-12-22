"""Compare two frozen field team samples, keeping planning and review separate."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from .contingency_cases import CHANGES, LEVELS, ROLES, contrast
from .contingency_packets import analyze
from .domain import encode
from .packet_evidence import checked_report

PREFIX = {"worker": "work", "reviewer": "check"}


class Sample(NamedTuple):
    seed: int
    worker: str
    reviewer: str


def _outliers(seed: int, role: str) -> list[str]:
    # Exclude the whole pair if either shift goes outside the generator's initial ranges.
    flagged = []
    for level in LEVELS:
        for change in CHANGES:
            first, second, _ = contrast(seed, level, change, role)
            if any(
                max(p.day.minutes) > 8 or any(j.minutes < 2 or j.points > 15 for j in p.day.x + p.day.y)
                for p in (first, second)
            ):
                flagged.append(f"{level}/{change}")
    return flagged


def _sum_counts(counts: list[dict]) -> dict:
    result = {}
    for name in counts[0]:
        if name == "violations":
            errors: Counter[str] = Counter()
            for row in counts:
                errors.update(row[name])
            result[name] = dict(errors)
        else:
            result[name] = sum(row[name] for row in counts)
    return result


def _combined(records: list[dict], excluded: list[list[str]]) -> dict:
    matched = all(r["procedure"] == "matched" for r in records)
    if any(r["totals"] is None for r in records):
        return {"matched": False, "totals": None}
    passes = [
        {f"{size}/{change}" for size, changes in r["pair_passes"].items() for change in changes}
        for r in records
    ]
    outcomes = {
        f"{level}/{kind}": sum(f"{level}/{kind}" in p for p in passes) for level in LEVELS for kind in CHANGES
    }
    return {
        "matched": matched,
        "totals": _sum_counts([r["totals"] for r in records]),
        "levels": {size: _sum_counts([r["levels"][size] for r in records]) for size in LEVELS},
        "changes": {kind: _sum_counts([r["changes"][kind] for r in records]) for kind in CHANGES},
        "pair_passes": outcomes,
        "repeat": {
            label: sum(n == i for n in outcomes.values()) for i, label in enumerate(("never", "once", "both"))
        },
        "in_range": {
            "pairs": sum(r["totals"]["pairs"] - len(skip) for r, skip in zip(records, excluded, strict=True)),
            "pairs_verified": sum(len(p.difference(skip)) for p, skip in zip(passes, excluded, strict=True)),
        },
    }


def _limits(records: list[dict]) -> dict | None:
    if any(row["totals"] is None for row in records):
        return None
    result = {}
    for level in LEVELS:
        counts = [row["levels"][level] for row in records]
        result[level] = {
            "full": sum(c["pairs_verified"] == c["pairs"] for c in counts),
            "zero": sum(c["pairs_verified"] == 0 for c in counts),
        }
    return result


def compare(root: Path, samples: tuple[Sample, ...]) -> dict:
    if (
        len(samples) != 2
        or any(type(s.seed) is not int for s in samples)
        or samples[0].seed == samples[1].seed
    ):
        raise ValueError("expected two distinct integer seeds")
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected a regular study directory")
    labels = None
    packets: dict[str, dict] = {}
    for sample in samples:
        for role in ROLES:
            name = f"{PREFIX[role]}-{sample.seed}"
            result = analyze(root / name, getattr(sample, role))
            if result["seed"] != sample.seed or result["role"] != role:
                raise ValueError("packet seed or role does not match the assignment")
            settings = tuple(result["settings"])
            if labels is None:
                labels = settings
            elif settings != labels:
                raise ValueError("settings must be identical and in the same order")
            packets[name] = {
                **result,
                "excluded_pairs": _outliers(sample.seed, role),
                "limits": _limits(list(result["settings"].values())),
            }
    assert labels is not None
    settings: dict[str, dict] = {label: {} for label in labels}
    for role in ROLES:
        paired = [packets[f"{PREFIX[role]}-{s.seed}"] for s in samples]
        excluded = [p["excluded_pairs"] for p in paired]
        for label in labels:
            settings[label][role] = _combined([p["settings"][label] for p in paired], excluded)
    return {
        "format": "iraa-field-team-comparison/1",
        "seeds": [s.seed for s in samples],
        "order": list(labels),
        "all_matched": all(p["all_matched"] for p in packets.values()),
        "packets": packets,
        "settings": settings,
        "limits": {role: _limits([r[role] for r in settings.values()]) for role in ROLES},
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="parent of work-SEED and check-SEED directories")
    parser.add_argument(
        "--sample",
        action="append",
        nargs=3,
        required=True,
        metavar=("SEED", "WORK_DIGEST", "CHECK_DIGEST"),
        help="supply once for each of the two samples in collection order",
    )
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        samples = tuple(Sample(int(s), w, c) for s, w, c in args.sample)
        data = compare(args.root, samples)
        if args.check is not None:
            data = checked_report(args.check, data)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(encode(data))


if __name__ == "__main__":
    main()
