"""Count complete mornings lost and give a shortest failing prefix."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
from math import perm

from .desk import District, trace


@dataclass(frozen=True)
class Outcome:
    lost: int
    miss: str


@lru_cache(maxsize=128)
def replay(day: District, priority: str) -> Outcome:
    if sorted(priority) != list(day.teachers):
        raise ValueError("expected a teacher permutation")
    choices = tuple(sum(1 << priority.index(t) for t in row) for row in day.eligible)

    @cache
    def visit(remaining: int, free: int, calls: int) -> Outcome:
        if calls == 0:
            return Outcome(0, "")
        count = 0
        shortest = ""
        unseen = remaining
        while unseen:
            school = unseen & -unseen
            unseen ^= school
            i = school.bit_length() - 1
            available = choices[i] & free
            if available:
                teacher = available & -available
                after = visit(remaining ^ school, free ^ teacher, calls - 1)
                if not after.lost:
                    continue
                count += after.lost
                prefix = day.schools[i] + after.miss
            else:
                # All completions of this prefix lose. Never count a later failure twice.
                count += perm(remaining.bit_count() - 1, calls - 1)
                prefix = day.schools[i]
            if not shortest or len(prefix) < len(shortest):
                shortest = prefix
        return Outcome(count, shortest)

    result = visit((1 << len(choices)) - 1, (1 << day.staff) - 1, day.calls)
    visit.cache_clear()
    if result.lost:
        sent = trace(day, priority, result.miss)
        if len(sent) != len(result.miss) or not sent.endswith("-"):
            raise AssertionError("counterexample does not reproduce the failure")
    return result
