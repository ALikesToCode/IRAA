"""Synthetic paired districts with a single standby call already paid for."""

from __future__ import annotations

from itertools import islice, product
from random import Random

from ..switchboard.core import Grid, Plan, conflicts
from ..switchboard.design import District, changes
from ..switchboard.independent import replay
from ..switchboard.sample import BLOCKS, transpose
from .exact import solutions, survivors
from .trial import brief
from .witness import alternate, pencil

CALLS = tuple(x for x in product("123", repeat=4) if len(set(x)) == 3)


def candidate(rng: Random, n: int) -> Grid:
    p, q = rng.sample(range(n), n), rng.sample(range(n), n)
    cells = [[""] * (2 * n) for _ in range(2 * n)]
    call = rng.randrange(n * n)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            values = rng.choice(CALLS if i * n + j == call else BLOCKS)
            cells[i][j], cells[i][n + b], cells[n + a][j], cells[n + a][n + b] = values
    return tuple("".join(row) for row in cells)


def _clear(grid: Grid) -> bool:
    other = transpose(grid)
    return (
        all(len(set(line)) == 3 for line in grid + other)
        and len(set(grid)) == len(grid)
        and len(set(other)) == len(other)
    )


def _bounded(grid: Grid, expected: frozenset[Plan]) -> bool:
    search = pencil(grid)
    if search.answers != expected:
        raise ValueError("paper search disagrees")
    return 150 <= search.guesses <= 320 and search.depth <= 7 and len(brief(grid).encode()) < 4000


def _check(grid: Grid, expected: frozenset[Plan]) -> None:
    if set(alternate(grid)) != expected:
        raise ValueError("bay search disagrees")
    for plan in expected:
        misses = conflicts(grid, plan)
        if len(misses) != 1 or misses != replay(grid, plan):
            raise ValueError("expected one standby call")


def draw(key: int) -> District:
    rng = Random(key)
    for attempt in range(1, 20001):
        grid = candidate(rng, 6)
        if not _clear(grid) or min(survivors(grid)) < 3:
            continue
        plans = frozenset(islice(solutions(grid), 2))
        if len(plans) != 1 or not _bounded(grid, plans):
            continue
        _check(grid, plans)
        (plan,) = plans
        for changed in changes(grid, rng):
            if not _clear(changed) or len(conflicts(changed, plan)) <= 1 or min(survivors(changed)) < 3:
                continue
            if next(solutions(changed), None) is not None or not _bounded(changed, frozenset()):
                continue
            _check(changed, frozenset())
            if len(replay(changed, plan)) != 2:
                raise ValueError("old plan must need two calls")
            return District(grid, changed, attempt)
    raise ValueError("no eligible district")
