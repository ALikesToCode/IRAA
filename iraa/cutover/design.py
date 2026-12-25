"""Choose two service lists separated by a single desk's change of register."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from itertools import combinations
from random import Random

from .sheet import BITS, GOAL, ROWS, STEPS, Duty, Sheet
from .solve import ALL, Routes, distances, serving


@dataclass(frozen=True)
class Pair:
    before: Sheet
    after: Sheet
    attempt: int


@cache
def catalog() -> dict[Duty, int]:
    entries = {}
    for triple in combinations(BITS, 3):
        for mask in range(1, 7):
            old = sum(bit for i, bit in enumerate(triple) if mask & (1 << i))
            duty = Duty(old, sum(triple) - old)
            if duty.valid():
                entries[duty] = serving(duty)
    return entries


def candidates(states: int) -> Routes | None:
    start = distances(states, 0)
    if start.get(GOAL) not in (21, 23) or len(start) < 100 or sum(v == 1 for v in start.values()) < 3:
        return None
    finish = distances(states, GOAL)
    if sum(v == 1 for v in finish.values()) < 3:
        return None
    if distances(states, 0, no_rollback=True).get(GOAL, STEPS + 1) <= STEPS:
        return None
    return Routes(start, finish)


def separated(before: Routes, after: Routes) -> bool:
    """An alignment within two edits could never be this far apart."""
    left = before.corridor()
    right = after.corridor()
    for t in range(3, STEPS - 2):
        a = [x for x, (lo, hi) in left.items() if lo <= t <= hi and (t - lo) % 2 == 0]
        b = [x for x, (lo, hi) in right.items() if lo <= t + 2 and hi >= t - 2]
        if a and b and all((x ^ y).bit_count() > 2 for x in a for y in b):
            return True
    return False


def alternatives(rows: tuple[Duty, ...]):
    for i, row in enumerate(rows):
        for bit in BITS:
            if not bit & (row.old | row.new):
                continue
            change = Duty(row.old ^ bit, row.new ^ bit)
            if change not in rows and change in catalog():
                yield i, change


def find_pair(rows: tuple[Duty, ...], attempt: int) -> Pair | None:
    masks = catalog()
    forward = [ALL]
    backward = [ALL]
    for row in rows:
        forward.append(forward[-1] & masks[row])
    before = candidates(forward[-1])
    if before is None:
        return None
    for row in reversed(rows):
        backward.append(backward[-1] & masks[row])
    path = before.shortest()
    route = 1
    state = 0
    for desk in path:
        state ^= 1 << (ord(desk) - ord("A"))
        route |= 1 << state
    for i, change in alternatives(rows):
        if route & ~masks[change] == 0:
            continue
        after = candidates(forward[i] & backward[len(rows) - i - 1] & masks[change])
        if after is not None and separated(before, after):
            return Pair(Sheet(rows), Sheet((*rows[:i], change, *rows[i + 1 :])), attempt)
    return None


def draw(key: int) -> Pair:
    rng = Random(key)
    pool = list(catalog())
    for attempt in range(1, 100_001):
        rows = tuple(rng.sample(pool, ROWS))
        pair = find_pair(rows, attempt)
        if pair is not None:
            return pair
    raise ValueError("no qualifying pair within the draw limit")
