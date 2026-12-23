"""Replay dispatch disagreements on small districts and two sets of practice districts."""

from __future__ import annotations

import argparse
from collections import Counter
from itertools import permutations, product
from pathlib import Path
from statistics import median

from ..domain import digest, encode
from ..packet_evidence import checked_report
from .cases import district
from .desk import District, Plan
from .mark import mark
from .sampling import experiment
from .scenarios import covers
from .solver import solve
from .witness import witness


def small_districts() -> dict:
    """Compare all legal submissions in every winnable three-by-three district."""
    teams = ("A", "B", "C", "AB", "AC", "BC", "ABC")
    counts: Counter[str] = Counter()
    for rows, calls in product(product(teams, repeat=3), range(1, 4)):
        day = District((1, 1, 1), rows, calls)
        orders = tuple("".join(p) for p in permutations(day.schools, calls))
        for hold in (False, True):
            if solve(day).policy(hold).cost is None:
                continue
            for roster in teams:
                wait = "-" if hold and calls > 1 else ""
                options = ["".join(sorted(set(roster) & set(row))) + wait for row in rows]
                for first in product(*options):
                    plan = Plan(roster, "".join(first))
                    counts[_compare(day, hold, plan, orders)] += 1
    return {"districts": len(teams) ** 3 * 3, "plans": counts.total(), "reasons": dict(counts)}


def _compare(day: District, hold: bool, plan: Plan, orders: tuple[str, ...]) -> str:
    row = mark(day, hold, plan.raw())
    if (
        covers(day, hold, plan, orders, fixed=True) != (row["failed_openings"] == 0)
        or covers(day, hold, plan, orders, fixed=False) != row["team_safe"]
    ):
        raise AssertionError("scenario replay disagrees with the grader")
    if row["failed_openings"]:
        proof = witness(day, hold, plan.raw())["orders"]
        if not proof or (not row["hindsight"] and len(proof) != 1):
            raise AssertionError("expected a witness, with a single order for a shortage")
    return row["reason"]


def _replay(row: dict) -> list[list]:
    _, day = district(row["seed"], row["size"])
    hold = row["hold"]
    original = solve(day).policy(hold).sample(day)
    if original.raw().decode() != row["original"]:
        raise AssertionError("different reference opening")
    records = []
    for school, action, lost in row["changes"]:
        index = day.schools.index(school)
        plan = Plan(original.roster, original.first[:index] + action + original.first[index + 1 :])
        orders = tuple(witness(day, hold, plan.raw())["orders"])
        if bool(orders) != bool(lost) or not all(order.startswith(school) for order in orders):
            raise AssertionError("scenario set disagrees with number of uncovered orders or first caller")
        for i in range(len(orders)):
            if not covers(day, hold, plan, orders[:i] + orders[i + 1 :], fixed=True):
                raise AssertionError("removing one order did not restore coverage")
        records.append([school, action, lost, list(orders)])
    return records


def _summary(lengths: list[int]) -> dict:
    return {
        "count": len(lengths),
        "single": lengths.count(1),
        "minimum": min(lengths, default=None),
        "median": median(lengths) if lengths else None,
        "maximum": max(lengths, default=None),
    }


def replay() -> dict:
    changes = []
    for start in (20101, 30101):
        for row in experiment(start)["rows"]:
            changes.extend([row["seed"], row["size"], row["hold"], *change] for change in _replay(row))
    return {
        "format": "iraa-reserve-witness-study/1",
        "small": small_districts(),
        "edits": len(changes),
        "unsafe": _summary([len(row[-1]) for row in changes if row[-2]]),
        "one_unserved": _summary([len(row[-1]) for row in changes if row[-2] == 1]),
        "witnesses_sha256": digest(changes),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        report = replay()
        print(encode(checked_report(args.check, report) if args.check else report))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
