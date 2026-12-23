"""Check two named settings on the same paired jobs and remove one draw at a time."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from pathlib import Path

from .calibration import assess
from .contrasts import compare, pair_keys
from .domain import encode
from .packet_evidence import checked_report, read_object, validate_settings


def _participant(study: dict, label: str) -> dict:
    for condition, group in study["conditions"].items():
        if label in group["settings"]:
            row = group["settings"][label]
            return {
                "status": "matched",
                "condition": condition,
                "passed": row["passed"],
                "loss_draws": row["loss_seeds"],
                "recurring": row["recurring"],
            }
    return {"status": study["excluded"].get(label, "unassigned")}


def _draws(report: dict, labels: tuple[str, str]) -> list[dict]:
    pairs = pair_keys(report)
    change = compare(report, labels)["comparison"]
    rows = []
    for seed in sorted(report["seeds"]):
        keys = {key for key, draw in pairs.items() if draw == seed}
        rows.append(
            {
                "draw": seed,
                "both": len(keys.intersection(change["both"])),
                "first_only": len(keys.intersection(change["lost"])),
                "second_only": len(keys.intersection(change["gained"])),
                "neither": len(keys.intersection(change["neither"])),
            }
        )
    return rows


def _paired(report: dict, labels: tuple[str, str], first: dict, second: dict) -> dict:
    rows = _draws(report, labels)
    counts = {key: sum(r[key] for r in rows) for key in ("both", "first_only", "second_only", "neither")}
    gap = counts["first_only"] - counts["second_only"]
    # Multiple edits or sizes can share one draw. Remove all its pairs together.
    for r in rows:
        r["gap_without_draw"] = gap - r["first_only"] + r["second_only"] if len(rows) > 1 else None
    both = None
    if first["recurring"] is not None and second["recurring"] is not None:
        both = first["recurring"] and second["recurring"]
    return {
        **counts,
        "split_draws": sum(bool(r["first_only"] or r["second_only"]) for r in rows),
        "first_minus_second": gap,
        "both_recurring": both,
        "draws": rows,
    }


def _study(report: dict, labels: tuple[str, str]) -> dict:
    study = assess(report)
    first, second = (_participant(study, label) for label in labels)
    paired = None
    if first["status"] == second["status"] == "matched":
        if first["condition"] != second["condition"]:
            raise ValueError("choose two settings in the same condition")
        paired = _paired(report, labels, first, second)
    return {
        "source_sha256": study["source_sha256"],
        "manifest_sha256": study["manifest_sha256"],
        "primary": study["primary"],
        "protocol_size": study["protocol_size"],
        "pairs": study["pairs"],
        "first": first,
        "second": second,
        "comparison": paired,
    }


def matchup(reports: Iterable[dict], first: str, second: str) -> dict:
    labels = (first, second)
    validate_settings(labels, ())
    studies = {}
    for report in reports:
        kind = report["format"]
        if kind in studies:
            raise ValueError("expected one report per study")
        studies[kind] = _study(report, labels)
    if not studies:
        raise ValueError("expected study reports")
    return {"format": "iraa-matchup/1", "first": first, "second": second, "studies": studies}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--compare", required=True, nargs=2, metavar=("FIRST", "SECOND"))
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        result = matchup((read_object(path) for path in args.reports), *args.compare)
        print(encode(checked_report(args.check, result) if args.check else result))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError) as exc:
        parser.error(f"could not compare results: {exc}")


if __name__ == "__main__":
    main()
