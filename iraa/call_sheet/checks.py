"""Cross-check a call sheet using partial readings, without generating corrupted records."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from itertools import combinations, product


@dataclass(frozen=True)
class Audit:
    fastest: int
    fixed: int
    first: dict[str, int]
    handoffs: dict[str, int]


def _fixed(rows: list, offices: list[str], costs: list[int]) -> int:
    # With changes at only two offices, each record can blame the opposite office.
    differences = [
        [index for index, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        for (a, route), (b, other) in combinations(rows, 2)
        if route != other
    ]
    valid = []
    for keep in product((False, True), repeat=len(costs)):
        if all(len({offices[i] for i in columns if keep[i]}) >= 3 for columns in differences):
            valid.append(sum(c for i, c in enumerate(costs) if keep[i]))
    if not valid:
        raise ValueError("no fixed list can distinguish all destinations")
    return min(valid)


def independent(facts: dict) -> Audit:
    """For each call history, count distinct disagreeing offices separately for every row."""
    keys = sorted(facts["checks"])
    rows = facts["records"]
    offices = [facts["checks"][k]["office"] for k in keys]
    costs = [facts["checks"][k]["minutes"] for k in keys]
    fixed = _fixed(rows, offices, costs)
    empty = "?" * len(keys)

    def ask(prefix: str, j: int) -> int:
        return costs[j] + max(value(prefix[:j] + bit + prefix[j + 1 :]) for bit in "01")

    @cache
    def value(prefix: str) -> int:
        seen = [(office_index, x) for office_index, x in enumerate(prefix) if x != "?"]
        routes = set()
        for bits, route in rows:
            if len({offices[j] for j, answer in seen if bits[j] != answer}) <= 1:
                routes.add(route)
        if len(routes) < 2:
            return 0
        return min(ask(prefix, j) for j, x in enumerate(prefix) if x == "?")

    first = {k: ask(empty, j) for j, k in enumerate(keys)}
    handoffs = {}
    for i, name in enumerate(keys):
        after = {}
        for bit in "01":
            prefix = empty[:i] + bit + empty[i + 1 :]
            after[bit] = {k: ask(prefix, j) for j, k in enumerate(keys) if i != j}
        for a, x in after["0"].items():
            for b, y in after["1"].items():
                handoffs[name + a + b] = costs[i] + max(x, y)
    return Audit(min(first.values()), fixed, first, handoffs)
