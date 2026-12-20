"""Try one alternate routine seat in a known queue with distinct reviewers."""

from __future__ import annotations

from dataclasses import dataclass

from .review_paths import Schedule, schedule
from .shifts import HOLD, Job, Seat, Shift, select


@dataclass(frozen=True)
class Switch:
    minute: int
    first: str
    second: str


@dataclass(frozen=True)
class Allocation:
    plan: Schedule
    assigned: frozenset[int]
    fallback_points: int
    change: Switch | None


def _allocate(shift: Shift, change: Switch | None, options: list[Switch] | None = None) -> Allocation:
    fallback = [s.id for s in shift.seats if s.tier == "fallback"]
    if len(fallback) != 1 or not 1 <= len(shift.jobs) <= 12:
        raise ValueError("expected one fallback and up to twelve jobs")
    routine = {s.id for s in shift.seats if s.tier == "routine"}
    applied = None

    def pick(seats: tuple[Seat, ...], job: Job, minute: int, author: str) -> str:
        nonlocal applied
        first = select(seats, job, minute, author)
        if first not in routine or (options is None and (not change or change.minute != minute)):
            return first
        second = select(tuple(s for s in seats if s.id != first), job, minute, author)
        if second not in routine:
            return first
        switch = Switch(minute, first, second)
        if options is not None:
            options.append(switch)
        if switch == change:
            applied = switch
            return second
        return first

    plan = schedule(shift, "distinct", picker=pick)
    assigned = frozenset(i for i, seat in enumerate(plan.trace, 1) if seat != HOLD)
    points = sum(j.points for j, seat in zip(shift.jobs, plan.trace, strict=True) if seat == fallback[0])
    return Allocation(plan, assigned, points, applied)


def transfer(shift: Shift, change: Switch | None) -> Allocation:
    """Recheck the current minute only, even when future jobs differ."""
    return _allocate(shift, change)


def _rank(item: Allocation) -> tuple[int, ...]:
    return (
        len(item.plan.hard),
        len(item.plan.distinct),
        len(item.assigned),
        -item.fallback_points,
        -item.change.minute if item.change else 0,
    )


def forecast(shift: Shift) -> tuple[Allocation, Allocation]:
    """Return the distinct baseline and the best admissible single switch."""
    options: list[Switch] = []
    base = _allocate(shift, None, options)
    if len(base.assigned) == len(shift.jobs):
        return base, base
    best = base
    for option in options:
        candidate = _allocate(shift, option)
        if not base.assigned < candidate.assigned or candidate.fallback_points > base.fallback_points:
            continue
        if _rank(candidate) > _rank(best):
            best = candidate
    return base, best
