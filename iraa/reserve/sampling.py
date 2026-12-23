"""Measure the blind spots of sampled dispatch checks on separate practice districts."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from statistics import median

from ..domain import encode
from ..packet_evidence import checked_report, read_object
from .cases import SIZES, Assignment, assignments
from .desk import District
from .orders import Orders, count_orders
from .solver import solve


def _changes(task: Assignment) -> dict:
    day = task.day
    rule = solve(day).policy(task.hold)
    plan = rule.sample(day)
    desk = Orders(day, task.hold)
    try:
        rows = desk.first(plan.roster)
        moves: list[list] = []
        for caller, action, choices in zip(
            day.schools, plan.first, rule.options(rule.cheapest[0]), strict=True
        ):
            if {t for t, n in rows[caller].items() if not n} != set(choices):
                raise AssertionError("call order count disagrees with guaranteed openings")
            moves.extend([caller, t, n] for t, n in rows[caller].items() if t != action)
        return {
            "seed": task.seed,
            "size": task.size,
            "hold": task.hold,
            "orders": desk.total,
            "original": plan.raw().decode(),
            "changes": moves,
        }
    finally:
        desk.clear()


def _summary(rows: list[dict]) -> dict:
    totals = {r["orders"] for r in rows}
    if len(totals) != 1:
        raise ValueError("expected districts with equal numbers of call orders")
    days = totals.pop()
    losses = [n for r in rows for _, _, n in r["changes"]]
    unsafe = [n for n in losses if n]
    return {
        "orders": days,
        "cases": len(rows),
        "changes": len(losses),
        "unsafe": len(unsafe),
        "exactly_one": unsafe.count(1),
        "cases_with_one": sum(any(n == 1 for _, _, n in r["changes"]) for r in rows),
        "median_unserved": median(unsafe) if unsafe else None,
        "missed_99_percent": sum(100 * (days - n) ** 100 >= 99 * days**100 for n in unsafe),
        "frequencies": [list(pair) for pair in sorted(Counter(losses).items())],
    }


def experiment(start: int = 20101, groups: int = 8) -> dict:
    if type(start) is not int or type(groups) is not int or groups < 1:
        raise ValueError("supply a starting seed and positive group count")
    rows = []
    for j in range(groups):
        base = start + j * 4
        rows.extend(_changes(t) for t in assignments(tuple(range(base, base + 4))))
    return {
        "format": "iraa-reserve-sampling/1",
        "start": start,
        "groups": groups,
        "rows": rows,
        "summary": {s: _summary([r for r in rows if r["size"] == s]) for s in SIZES},
    }


def load_request(request: Path) -> tuple[District, bool]:
    doc = read_object(request)
    day = District(
        tuple(doc["fee"][t] for t in sorted(doc["fee"])),
        tuple(doc["eligible"][s] for s in doc["schools"]),
        doc["calls"],
    )
    hold = doc["hold_allowed"]
    if (encode(doc) + "\n").encode() != day.document(hold):
        raise ValueError("expected a reserve dispatch request")
    return day, hold


def explain(request: Path, reply: Path) -> dict:
    day, hold = load_request(request)
    return count_orders(day, hold, reply.read_bytes())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("experiment", help="try every legal single opening change")
    generate.add_argument("--start", type=int, default=20101)
    generate.add_argument("--groups", type=int, default=8)
    count = commands.add_parser("explain", help="count unserved orders for one legal reply")
    count.add_argument("request", type=Path)
    count.add_argument("reply", type=Path)
    for child in (generate, count):
        child.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        data = (
            experiment(args.start, args.groups)
            if args.command == "experiment"
            else explain(args.request, args.reply)
        )
        print(encode(checked_report(args.check, data) if args.check else data))
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
