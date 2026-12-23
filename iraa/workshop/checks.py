"""Derive guarantees from visible sheets by extending active placements to possible holds."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations


def authorized(sheets: dict) -> list[str]:
    offers = sheets["offers"]
    decisions = sheets["approvals"]
    result = []
    for site in sorted(offers):
        signed = [(n, choice) for s, n, choice in decisions if s == site and choice != "draft"]
        if signed and max(signed)[1] == "yes":
            result.append(site)
    return result


def counts(sheets: dict, route: str, active: str) -> int:
    stops = sheets["buses"][route]
    return sum(
        students
        for group, students in sheets["schools"].items()
        if any(group in stops[site] for site in active)
    )


def _affordable(offers: dict, sites: list[str], size: int, credits: int) -> dict[int, str]:
    result = {}

    def extend(start: int, left: int, spent: int, mask: int, chosen: str) -> None:
        if not left:
            result[mask] = chosen
            return
        for i in range(start, len(sites) - left + 1):
            new_cost = spent + offers[sites[i]]
            if new_cost <= credits:
                extend(i + 1, left - 1, new_cost, mask | (1 << i), chosen + sites[i])

    extend(0, size, 0, 0, "")
    return result


def values(sheets: dict, reserve: int, teams: int, budget: int) -> dict[str, dict[str, int]]:
    """For each bus schedule, process placements in decreasing order of attendance.

    Index holds by site using bit sets. The first placement that fits a hold under
    that schedule establishes its attainable count, regardless of other schedules.
    """
    sites = authorized(sheets)
    holds = _affordable(sheets["offers"], sites, reserve, budget)
    indices = [0] * len(sites)
    for slot, mask in enumerate(holds):
        for i in range(len(sites)):
            if mask & (1 << i):
                indices[i] |= 1 << slot
    names = list(holds.values())
    all_slots = (1 << len(holds)) - 1
    possible = {}
    for group in combinations(range(len(sites)), teams):
        slots = all_slots
        for i in group:
            slots &= indices[i]
        if slots:
            possible["".join(sites[i] for i in group)] = slots
    result = defaultdict(dict)
    for route in sheets["buses"]:
        remaining = all_slots
        for count, slots in sorted(
            ((counts(sheets, route, a), p) for a, p in possible.items()), reverse=True
        ):
            matches = remaining & slots
            remaining ^= matches
            while matches:
                bit = matches & -matches
                result[names[bit.bit_length() - 1]][route] = count
                matches ^= bit
            if not remaining:
                break
        if remaining:
            raise ValueError("uncovered reservation")
    return dict(result)


def verify(
    sheets: dict, reserve: int, teams: int, budget: int
) -> tuple[int, tuple[str, ...], int, int | None]:
    scores = {key: min(row.values()) for key, row in values(sheets, reserve, teams, budget).items()}
    ranks = sorted(set(scores.values()), reverse=True)
    if not ranks:
        raise ValueError("no affordable reservation")
    best = ranks[0]
    choices = tuple(sorted(key for key, value in scores.items() if value == best))
    return best, choices, len(scores), ranks[1] if len(ranks) > 1 else None
