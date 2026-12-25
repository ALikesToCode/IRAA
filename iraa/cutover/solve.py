"""Find minimum move counts and test whether an order can be fixed in two edits."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .sheet import BITS, DESKS, GOAL, STATES, STEPS, Duty, Sheet

# One bit per possible assignment. Desk i alternates in runs of 2**i states.
ALL = (1 << STATES) - 1
NEW = tuple((ALL // ((1 << b) + 1)) << b for b in BITS)


def serving(duty: Duty) -> int:
    covered = 0
    for bit, new in zip(BITS, NEW, strict=True):
        if bit & duty.old:
            covered |= ALL ^ new
        if bit & duty.new:
            covered |= new
    return covered


def allowed(sheet: Sheet) -> int:
    states = ALL
    for duty in sheet.duties:
        states &= serving(duty)
    return states


def distances(states: int, start: int, *, no_rollback: bool = False) -> dict[int, int]:
    table = states.to_bytes(STATES // 8, "little")
    if not table[start // 8] & (1 << (start % 8)):
        raise ValueError("starting state leaves a service uncovered")
    queue = deque([start])
    moves = {start: 0}
    while queue:
        here = queue.popleft()
        for bit in BITS:
            there = here ^ bit
            if there in moves or (no_rollback and bit & here & GOAL):
                continue
            if table[there // 8] & (1 << (there % 8)):
                moves[there] = moves[here] + 1
                queue.append(there)
    return moves


@dataclass(frozen=True)
class Routes:
    start: dict[int, int]
    finish: dict[int, int]

    def corridor(self) -> dict[int, tuple[int, int]]:
        return {s: (d, STEPS - self.finish[s]) for s, d in self.start.items() if d + self.finish[s] <= STEPS}

    def shortest(self) -> str:
        here = 0
        route = ""
        while here != GOAL:
            for desk, bit in zip(DESKS, BITS, strict=True):
                if self.finish.get(here ^ bit) == self.finish[here] - 1:
                    route += desk
                    here ^= bit
                    break
            else:
                raise ValueError("broken distance table")
        return route


def solve(sheet: Sheet) -> Routes:
    states = allowed(sheet)
    start = distances(states, 0)
    if GOAL not in start:
        raise ValueError("no changeover possible")
    return Routes(start, distances(states, GOAL))


def near(order: str, finish: dict[int, int]) -> bool:
    """Align a prefix with a feasible walk, allowing two single-letter edits in all."""
    if len(order) > STEPS + 2:
        return False
    pending = [(0, 0, 0, 0)]
    seen = set()
    while pending:
        state, i, length, used = pending.pop()
        if used > 2 or length + finish.get(state, STEPS + 1) > STEPS:
            continue
        if (state, i, length, used) in seen:
            continue
        seen.add((state, i, length, used))
        if i == len(order) and state == GOAL:
            return True
        if i < len(order) and used < 2:
            pending.append((state, i + 1, length, used + 1))
        for desk, bit in zip(DESKS, BITS, strict=True):
            there = state ^ bit
            if there not in finish:
                continue
            if used < 2:
                pending.append((there, i, length + 1, used + 1))
            if i < len(order):
                pending.append((there, i + 1, length + 1, used + (order[i] != desk)))
    return False
