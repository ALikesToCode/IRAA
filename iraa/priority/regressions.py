"""Did a replacement fix the reported incident while breaking other mornings?"""

from __future__ import annotations

import argparse
from functools import cache, lru_cache
from hashlib import sha256
from math import perm
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import checked_report, responses
from .cases import Assignment, assignments
from .desk import District, parse, trace
from .replay import replay
from .results import report


@lru_cache(maxsize=128)
def _served_both(day: District, priority: str) -> int:
    """Run the two clerks on exactly the same calls with separate pools of teachers."""

    def choices(order: str) -> tuple[int, ...]:
        return tuple(sum(1 << order.index(t) for t in row) for row in day.eligible)

    old, new = choices(day.teachers), choices(priority)

    @cache
    def visit(unseen: int, before: int, after: int, left: int) -> int:
        if not left:
            return 1
        total = 0
        pending = unseen
        while pending:
            bit = pending & -pending
            pending ^= bit
            school = bit.bit_length() - 1
            a, b = before & old[school], after & new[school]
            # One miss rules out every completion of this prefix for the intersection.
            if a and b:
                total += visit(unseen ^ bit, before ^ (a & -a), after ^ (b & -b), left - 1)
        return total

    everyone = (1 << day.staff) - 1
    count = visit((1 << len(day.schools)) - 1, everyone, everyone, day.calls)
    visit.cache_clear()
    return count


def compare(day: District, priority: str) -> dict[str, int]:
    """Partition full mornings, even when the two lists fail at different calls."""
    orders = perm(len(day.schools), day.calls)
    lost_after = replay(day, priority).lost
    lost_before = replay(day, day.teachers).lost
    served = _served_both(day, priority)
    introduced = orders - lost_before - served
    result = {
        "served_both": served,
        "rescued": orders - lost_after - served,
        "introduced": introduced,
        "lost_both": lost_after - introduced,
    }
    if min(result.values()) < 0 or sum(result.values()) != orders:
        raise AssertionError("joint replay disagrees with the separate counts")
    return result


def _effect(day: District, raw: bytes, score: dict) -> dict | None:
    reply = parse(day, raw)
    if reply is None:
        if score["reason"] != "malformed":
            raise ValueError("missing a scored repair")
        return None
    counts = compare(day, reply.priority)
    if counts["lost_both"] + counts["introduced"] != score["lost"]:
        raise AssertionError("unexpected number of unserved mornings")
    fixed = None
    if score["example"]:
        fixed = "-" not in trace(day, reply.priority, reply.miss)
    return {"complaint_fixed": fixed, **counts}


def _inspect(root: Path, label: str, tasks: list[Assignment], seal: str, entry: dict) -> list | None:
    if entry["procedure"] == "missing":
        return None
    _, files = responses(root, label, len(tasks))
    raw = [p.read_bytes() for p in files]
    binding = {
        "setting": label,
        "manifest_sha256": seal,
        "response_sha256": [sha256(r).hexdigest() for r in raw],
        "items": entry["items"],
    }
    if digest(binding) != entry["score_sha256"]:
        raise ValueError("answers changed since grading")
    return [_effect(t.day, r, g) for t, r, g in zip(tasks, raw, entry["items"], strict=True)]


def diagnose(root: Path, expected: str) -> dict:
    study = report(root, expected)
    tasks = assignments(tuple(study["seeds"]))
    return {
        "format": "iraa-priority-regressions/1",
        "results_sha256": digest(study),
        "settings": {
            label: {
                "procedure": entry["procedure"],
                "assisted": entry["assisted"],
                "items": _inspect(root, label, tasks, expected, entry),
            }
            for label, entry in study["settings"].items()
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--expect", required=True)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        data = diagnose(args.root, args.expect)
        print(encode(checked_report(args.check, data) if args.check is not None else data))
    except (ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
