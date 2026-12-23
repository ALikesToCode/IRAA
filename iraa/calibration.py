"""Apply the published difficulty criteria separately to verified study reports."""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterable
from pathlib import Path

from .contrasts import (
    BUS,
    MAIL_SIZES,
    PRINT,
    PRIORITY,
    PYTHON_FIRST,
    RECALL,
    RESERVE,
    STOCK,
    WORKSHOP,
    compare,
)
from .domain import encode
from .mail_merge.results import ERRORS
from .packet_evidence import checked_report, read_object, validate_settings

# The cuts and sample sizes belong to these specific protocols. New studies
# need their own decisions before collection, even if they use similar tasks.
DRAWS = {
    WORKSHOP: 2,
    BUS: 3,
    PRINT: 3,
    RECALL: 3,
    RESERVE: 4,
    PRIORITY: 4,
    STOCK: 4,
    **dict.fromkeys(MAIL_SIZES, 3),
}


def _conditions(kind: str) -> tuple[tuple[str, bool, str | None], ...]:
    if kind in PYTHON_FIRST:
        return (("python", True, "primary"), ("unassisted", False, "unassisted"))
    if kind == RECALL:
        return (("archive", False, "primary"), ("sheets", True, "sheets"))
    if kind == RESERVE:
        return (("unassisted", False, "primary"), ("python", True, "python"))
    if kind == PRINT:
        return (("unassisted", False, "primary"), ("python", True, None))
    return (("first" if kind == WORKSHOP else "unassisted", False, "primary"),)


def _handoffs(row: dict, controls: list[dict]) -> None:
    for item, control in zip(row["items"], controls, strict=True):
        invalid, minutes, overrun = item["invalid"], item["minutes"], item["overrun"]
        if type(invalid) is not bool:
            raise ValueError("expected a handoff validity flag")
        if invalid:
            if minutes is not None or overrun is not None or item["verified"]:
                raise ValueError("invalid handoff with a recorded outcome")
            continue
        deadline = control["deadline"]
        if (
            type(minutes) is not int
            or type(deadline) is not int
            or min(minutes, deadline) < 0
            or type(overrun) is not int
            or overrun != max(0, minutes - deadline)
            or item["verified"] != (overrun == 0)
        ):
            raise ValueError("inconsistent handoff time")


def _validate(report: dict) -> None:
    kind = report["format"]
    if kind not in DRAWS:
        raise ValueError("no criteria for this study")
    if not re.fullmatch("[a-f0-9]{64}", report["manifest_sha256"]):
        raise ValueError("invalid manifest digest")
    validate_settings(tuple(report["settings"].keys()), ())
    for row in report["settings"].values():
        if kind != WORKSHOP:
            if row["procedure"] not in ("matched", "missing", "unrecorded", "departure"):
                raise ValueError("unknown procedure")
            if kind == BUS and row["procedure"] == "matched":
                _handoffs(row, report["controls"])
            continue
        if type(row["matched"]) is not bool:
            raise ValueError("expected a workshop match flag")
        if row["matched"]:
            if any(not isinstance(t, dict) for t in row["trials"].values()):
                raise ValueError("matched workshop is missing a trial")
            for counts in row["trials"]["1"]["seed"].values():
                for field in ("lost_guaranteed", "lost_first", "lost_replacement", "rejected"):
                    if type(counts[field]) is not int or counts[field] < 0:
                        raise ValueError("invalid workshop loss")


def _delivery(row: dict, controls: list[dict], eligible: bool) -> dict:
    cases = list(zip(controls, row["items"], strict=True))
    result = {}
    for error in ERRORS:
        seeds = sorted({control["seed"] for control, item in cases if item.get(error)})
        reported = row["totals"]["registers_by_error"][error]
        if type(reported) is not int or len(seeds) != reported:
            raise ValueError("inconsistent registers by error")
        result[error] = {"loss_seeds": seeds, "recurring": len(seeds) >= 2 if eligible else None}
    return result


def _condition(report: dict, data: dict, assisted: bool, group: str | None, full: bool) -> dict:
    kind = report["format"]
    eligible = full and group is not None
    settings = {}
    for label, result in data["settings"].items():
        if result["assisted"] != assisted:
            continue
        losses = result["loss_seeds"]
        if len(losses) > data["pairs"] - result["passed"]:
            raise ValueError("more affected draws than failed pairs")
        settings[label] = {
            "passed": result["passed"],
            "loss_seeds": losses,
            "recurring": len(losses) >= 2 if eligible else None,
        }
        if kind in MAIL_SIZES:
            settings[label]["by_error"] = _delivery(report["settings"][label], report["controls"], eligible)

    minimum = 2 if kind in (RECALL, RESERVE) or kind in PYTHON_FIRST else 3
    summary = data[group] if group else None
    counts = None
    distinguishes = None
    if summary:
        counts = {key: len(summary[key]) for key in ("all", "split", "none", "split_seeds")}
        if eligible:
            distinguishes = counts["split"] >= minimum and counts["split_seeds"] >= 2
    return {
        "settings": settings,
        "counts": counts,
        "required_splits": minimum if group else None,
        "distinguishes": distinguishes,
    }


def assess(report: dict) -> dict:
    """Summarize matched settings. Input provenance is checked by the source study."""
    _validate(report)
    data = compare(report)
    kind = report["format"]
    draws = len(report["seeds"])
    full = draws == DRAWS[kind]
    if kind == WORKSHOP:
        full = full and all(set(row["trials"]) == {"1", "2"} for row in report["settings"].values())
    conditions = _conditions(kind)
    return {
        "source_sha256": data["source_sha256"],
        "manifest_sha256": report["manifest_sha256"],
        "draws": draws,
        "expected_draws": DRAWS[kind],
        "protocol_size": full,
        "pairs": data["pairs"],
        "excluded": data["excluded"],
        "primary": conditions[0][0],
        "conditions": {
            name: _condition(report, data, assisted, group, full) for name, assisted, group in conditions
        },
    }


def assess_many(reports: Iterable[dict]) -> dict:
    studies = {}
    for report in reports:
        kind = report["format"]
        if kind in studies:
            raise ValueError("expected one report per study")
        studies[kind] = assess(report)
    if not studies:
        raise ValueError("expected study reports")
    return {"format": "iraa-calibration/1", "studies": studies}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        result = assess_many(read_object(path) for path in args.reports)
        print(encode(checked_report(args.check, result) if args.check else result))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError) as exc:
        parser.error(f"could not assess reports: {exc}")


if __name__ == "__main__":
    main()
