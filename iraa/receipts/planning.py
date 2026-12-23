"""Choose pages before seeing their contents. Prices add and every cheapest request counts."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import combinations
from typing import Literal

from .desk import Desk

Rule = Literal["current", "erasure", "delayed"]


@dataclass(frozen=True)
class Plan:
    cost: int
    request: str


def _requirements(desk: Desk) -> list[tuple[int, int]]:
    histories = desk.histories()
    if not histories:
        raise ValueError("counts have no possible history")
    pages = [set(group) for group, _ in desk.pages]

    def touched(diff: set[str]) -> int:
        return sum(1 << i for i, group in enumerate(pages) if diff & group)

    needs = set()
    for left, right in combinations(map(set, histories), 2):
        a, b = touched(left - right), touched(right - left)
        needs.add((min(a, b), max(a, b)))
    return sorted(needs, key=lambda pair: (pair[0] | pair[1]).bit_count())


def _masks(desk: Desk) -> Iterator[tuple[int, int]]:
    costs = [0]
    for _, price in desk.pages:
        costs += [c + price for c in costs]
    yield from sorted((cost, mask) for mask, cost in enumerate(costs))


def _enough(a: int, b: int, selected: int, fresh: int, rule: Rule) -> bool:
    if selected & fresh & (a | b):
        return True
    if rule == "current":
        return bool(selected & (a | b))
    if rule == "erasure":
        return (selected & (a | b)).bit_count() >= 2
    # Each history can hide its own extra deliveries on one page. The two
    # histories need not hide the same page to produce identical displays.
    return (selected & a).bit_count() >= 2 or (selected & b).bit_count() >= 2


def cheapest(desk: Desk, rule: Rule = "delayed") -> Plan | None:
    """Return a least-cost request, or None if even the entire catalogue is insufficient."""
    if rule not in ("current", "erasure", "delayed"):
        raise ValueError("unknown observation rule")
    fresh = sum(1 << i for i, code in enumerate(desk.codes) if code in desk.current)
    needs = _requirements(desk)
    for cost, mask in _masks(desk):
        if all(_enough(a, b, mask, fresh, rule) for a, b in needs):
            return Plan(cost, "".join(c for i, c in enumerate(desk.codes) if mask & (1 << i)))
    return None
