"""Measure how much a delayed page matters on paired synthetic dispatches."""

from __future__ import annotations

import argparse
from dataclasses import replace
from random import Random

from ..domain import digest, encode
from .desk import Desk, conflicts
from .planning import cheapest


def sample(seed: int) -> Desk:
    if type(seed) is not int or seed < 0:
        raise ValueError("expected a nonnegative seed")
    rng = Random(seed)
    schools = "ABCDEFGHIJ"

    def take(n: int) -> str:
        return "".join(sorted(rng.sample(schools, n)))

    actual = set(take(5))
    groups = [take(5), take(5)]
    totals = ((schools, 5), *((g, len(actual.intersection(g))) for g in groups))
    pages = tuple((take(rng.randint(2, 4)), rng.randint(1, 6)) for _ in range(12))
    return Desk(schools, totals, pages)


def _trial(desk: Desk) -> dict:
    row = {}
    for rule in ("current", "erasure", "delayed"):
        plan = cheapest(desk, rule)
        if plan is None:
            row[rule] = None
            continue
        collisions = conflicts(desk, plan.request)
        if rule == "delayed" and collisions:
            raise ValueError("a supposedly safe request confuses two dispatches")
        row[rule] = {"price": plan.cost, "conflicts": len(collisions)}
    return row


def investigate(seed: int) -> dict:
    desk = sample(seed)
    certified = replace(desk, current="a")
    original = _trial(desk)
    changed = _trial(certified)
    new_plan = cheapest(certified)
    old_price = original["delayed"]
    if old_price is not None and (new_plan is None or new_plan.cost > old_price["price"]):
        raise ValueError("a current page cannot raise the minimum price")
    return {
        "seed": seed,
        "possible_histories": len(desk.histories()),
        "uncertified": original,
        "certified": changed,
        "conflicts_without_certification": None
        if new_plan is None
        else len(conflicts(desk, new_plan.request)),
    }


def pilot(count: int) -> dict:
    if type(count) is not int or count < 1:
        raise ValueError("expected a positive number of dispatches")
    rows = [investigate(i) for i in range(1, count + 1)]
    both = [r for r in rows if r["uncertified"]["delayed"] is not None]
    cheaper = sum(r["certified"]["delayed"]["price"] < r["uncertified"]["delayed"]["price"] for r in both)
    possible = [r for r in rows if r["certified"]["delayed"] is not None]
    return {
        "format": "iraa-receipt-pilot/1",
        "first_seed": 1,
        "districts": count,
        "rows_sha256": digest(rows),
        "solvable_both": len(both),
        "solvable_only_with_certification": len(possible) - len(both),
        "solvable_neither": count - len(possible),
        "cheaper_when_certified_among_both": cheaper,
        "unsafe_without_certification_among_both": sum(
            bool(r["conflicts_without_certification"]) for r in both
        ),
        "below_safe_price_among_both": {
            variant: {
                rule: sum(r[variant][rule]["price"] < r[variant]["delayed"]["price"] for r in both)
                for rule in ("current", "erasure")
            }
            for variant in ("uncertified", "certified")
        },
        "unsafe_among_both": {
            variant: {
                rule: sum(bool(r[variant][rule]["conflicts"]) for r in both)
                for rule in ("current", "erasure", "delayed")
            }
            for variant in ("uncertified", "certified")
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=64)
    args = parser.parse_args(argv)
    try:
        print(encode(pilot(args.count)))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
