"""Compare two draft schedules for one de-identified queue. Never dispatch work."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

from .domain import digest, encode
from .lookahead import Allocation, forecast
from .protocol import decode
from .shifts import HOLD, Job, Seat, Shift, twins


def parse(data: object) -> Shift:
    if not isinstance(data, dict):
        raise TypeError("expected a shift object")
    seats, jobs = data.get("seats"), data.get("jobs")
    if not isinstance(seats, list) or not 1 <= len(seats) <= 26:
        raise ValueError("expected 1 to 26 seats")
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= 12:
        raise ValueError("expected 1 to 12 jobs")
    ids = set()
    for row in seats:
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError("invalid seat row")
        label, tier, *numbers = row
        if not isinstance(label, str) or not re.fullmatch("[A-Z]", label) or label in ids:
            raise ValueError("each seat needs a unique uppercase letter")
        ids.add(label)
        if tier not in ("routine", "fallback") or any(type(x) is not int or x < 0 for x in numbers):
            raise ValueError("invalid tier or seat counters")
    if sum(s[1] == "fallback" for s in seats) != 1:
        raise ValueError("expected exactly one fallback seat")
    for minute, row in enumerate(jobs, 1):
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("invalid job row")
        kind, points, parent = row
        if (
            kind not in ("implementation", "light", "review", "hard")
            or type(points) is not int
            or points <= 0
        ):
            raise ValueError("unknown job class or invalid cost")
        if type(parent) is not int or not 0 <= parent < minute or (kind == "review") != bool(parent):
            raise ValueError("only reviews need a parent, which must precede them")
    result = Shift(tuple(Seat(*s) for s in seats), tuple(Job(*j) for j in jobs))
    if data != result.facts():
        raise ValueError("expected the exact snapshot columns and no extra fields")
    return result


def _outline(shift: Shift, item: Allocation) -> dict:
    return {
        "trace": item.plan.trace,
        "fallback_points": item.fallback_points,
        "reviewed_groups": sorted(item.plan.distinct),
        "waiting": [i for i, choice in enumerate(item.plan.trace, 1) if choice == HOLD],
        "remaining": {
            seat.id: seat.remaining
            - sum(
                job.points
                for job, choice in zip(shift.jobs, item.plan.trace, strict=True)
                if choice == seat.id
            )
            for seat in shift.seats
        },
    }


def preview(shift: Shift) -> dict:
    base, planned = forecast(shift)
    return {
        "format": "iraa-queue-preview/1",
        "snapshot_sha256": digest(shift.facts()),
        "baseline": _outline(shift, base),
        "proposal": _outline(shift, planned),
        "switch": asdict(planned.change) if planned.change else None,
        "added_jobs": sorted(planned.assigned - base.assigned),
        "added_review_groups": sorted(planned.plan.distinct - base.plan.distinct),
    }


def read_snapshot(path: Path) -> Shift:
    return parse(_read(path))


def _read(path: Path) -> object:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 65_536:
        raise ValueError("expected a regular JSON file up to 64 KiB")
    return decode(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--example", action="store_true", help="emit an example snapshot")
    group.add_argument("--snapshot", type=Path)
    parser.add_argument("--verify", type=Path, help="compare a previous preview to a fresh computation")
    args = parser.parse_args(argv)
    if args.example and args.verify:
        parser.error("use --snapshot to check a preview")
    try:
        if args.example:
            result = twins(4000, "priority")[0].facts()
        else:
            result = preview(read_snapshot(args.snapshot))
            if args.verify and encode(_read(args.verify)) != encode(result):
                print("queue preview changed, recompute before using it", file=sys.stderr)
                return 1
    except (OSError, TypeError, ValueError) as exc:
        print(f"queue preview: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
