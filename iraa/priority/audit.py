"""Eliminate lists by replaying the calls that defeated an actual clerk."""

from __future__ import annotations

import json
from functools import cache
from math import factorial


@cache
def before(size: int, a: int, b: int) -> int:
    """Bit i is set if a comes before b in permutation i, in lexicographic order."""
    width = factorial(size - 1)
    mask = 0
    for first in range(size):
        if first == b:
            continue
        if first == a:
            block = (1 << width) - 1
        else:
            block = before(size - 1, a - int(a > first), b - int(b > first))
        mask |= block << (first * width)
    return mask


def _order(size: int, rank: int) -> list[int]:
    pool = [1 << i for i in range(size)]
    result = []
    while pool:
        first, rank = divmod(rank, factorial(len(pool) - 1))
        result.append(pool.pop(first))
    return result


type Trace = tuple[tuple[int, int], ...]


def _failure(rows: list[int], policy: list[int], calls: int) -> Trace | None:
    """Return each actual choice and all other eligible free teachers at that time."""
    dispatch = [0] * (1 << len(policy))
    for teacher in reversed(policy):
        for group in range(teacher, len(dispatch)):
            if teacher & group:
                dispatch[group] = teacher

    @cache
    def visit(schools: int, free: int, left: int) -> Trace | None:
        choices = [(row & free, i) for i, row in enumerate(rows) if schools >> i & 1]
        if any(pool == 0 for pool, _ in choices):
            return ()
        if all(pool.bit_count() >= left for pool, _ in choices):
            return None
        choices.sort(key=lambda item: item[0].bit_count())
        for pool, i in choices:
            chosen = dispatch[pool]
            later = visit(schools ^ (1 << i), free ^ chosen, left - 1)
            if later is not None:
                return ((chosen, pool ^ chosen), *later)
        return None

    path = visit((1 << len(rows)) - 1, sum(policy), calls)
    visit.cache_clear()
    return path


def _equivalent(size: int, remaining: int, trace: Trace) -> int:
    # For these callers a priority list making every recorded choice reaches
    # exactly the same dead end. No constraints come from the failed call.
    for chosen, alternatives in trace:
        while alternatives:
            other = alternatives & -alternatives
            alternatives ^= other
            remaining &= before(size, chosen.bit_length() - 1, other.bit_length() - 1)
    return remaining


def enumerate_safe(document: bytes, limit: int) -> tuple[str, ...]:
    """Independently check all permutations against the displayed school lists."""
    data = json.loads(document)
    teachers = data["teachers"]
    size = len(teachers)
    if not 1 <= size <= 10:
        raise ValueError("invalid number of teachers")
    rows = [sum(1 << teachers.index(c) for c in row) for row in data["eligible"].values()]
    live = (1 << factorial(size)) - 1
    winners = []
    while live:
        next_bit = live & -live
        policy = _order(size, next_bit.bit_length() - 1)
        failure = _failure(rows, policy, data["calls"])
        if failure is None:
            winners.append("".join(teachers[t.bit_length() - 1] for t in policy))
            if len(winners) > limit:
                raise ValueError("more safe priorities than expected")
            live ^= next_bit
        else:
            removed = _equivalent(size, live, failure)
            if not removed & next_bit:
                raise AssertionError("a failure must exclude its own priority list")
            live ^= removed
    return tuple(winners)
