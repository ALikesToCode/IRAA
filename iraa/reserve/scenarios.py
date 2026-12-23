"""Decide whether one dispatcher can serve a supplied set of possible mornings."""

from __future__ import annotations

from collections import defaultdict
from functools import cache

from .desk import District, Plan, parse, permitted


def _split(orders: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    tails: dict[str, list[str]] = defaultdict(list)
    for order in orders:
        tails[order[0]].append(order[1:])
    return {s: tuple(group) for s, group in tails.items()}


def covers(day: District, hold: bool, plan: Plan, orders: tuple[str, ...], *, fixed: bool) -> bool:
    """Try every legal response on shared prefixes. Never inspect the grader."""
    if type(hold) is not bool or type(fixed) is not bool:
        raise ValueError("expected boolean hold and opening rules")
    if parse(day, plan.raw()) != plan or not permitted(day, hold, plan):
        raise ValueError("expected a legal dispatch plan")
    if any(
        type(order) is not str
        or len(order) != day.calls
        or len(set(order)) != day.calls
        or not set(order) <= set(day.schools)
        for order in orders
    ) or len(set(orders)) != len(orders):
        raise ValueError("expected distinct full call orders")
    rows = {s: set(row) for s, row in zip(day.schools, day.eligible, strict=True)}
    first = dict(zip(day.schools, plan.first, strict=True)) if fixed else {}

    @cache
    def possible(tails: tuple[str, ...], pool: frozenset[str], wait: bool) -> bool:
        if not tails or not tails[0]:
            return True
        for school, group in _split(tails).items():
            choice = first.get(school) if len(tails[0]) == day.calls else None
            if not answer(school, group, pool, wait, choice):
                return False
        return True

    def answer(
        school: str, tails: tuple[str, ...], pool: frozenset[str], wait: bool, choice: str | None
    ) -> bool:
        eligible = pool & rows[school]
        immediate = eligible if choice is None else eligible.intersection(choice)
        if any(possible(tails, pool - {t}, wait) for t in immediate):
            return True
        if not wait or not tails[0] or choice not in (None, "-"):
            return False
        # Holding reveals exactly one more school. Both assignments must now
        # agree across the entire group with this two-call prefix.
        for second, rest in _split(tails).items():
            if not any(
                a != b and possible(rest, pool - {a, b}, False) for a in eligible for b in pool & rows[second]
            ):
                return False
        return True

    try:
        return possible(orders, frozenset(plan.roster), hold)
    finally:
        possible.cache_clear()
