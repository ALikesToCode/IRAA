"""A second search uses open bays directly. A third uses the printed chart."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import permutations

from ..switchboard.core import Grid, Map, Plan, chart, conflicts, size
from ..switchboard.pencil import Lines, Search, _cross_options, _propagate


def _routes(cost: tuple[Map, ...], left: int = 1, prefix: Map = ()) -> Iterator[Map]:
    if len(prefix) == len(cost):
        yield prefix
        return
    for a, fee in enumerate(cost[len(prefix)]):
        if fee <= left and a not in prefix:
            yield from _routes(cost, left - fee, (*prefix, a))


def alternate(grid: Grid) -> Iterator[Plan]:
    """Hold the column map fixed. Build row assignments with at most one conflict."""
    n = size(grid)
    bad = {
        (i, a, j, b)
        for i in range(n)
        for a in range(n)
        for j in range(n)
        for b in range(n)
        if not set("123").difference(grid[i][j], grid[i][n + b], grid[n + a][j], grid[n + a][n + b])
    }
    for q in permutations(range(n)):
        cost = tuple(
            tuple(sum((i, a, j, b) in bad for j, b in enumerate(q)) for a in range(n)) for i in range(n)
        )
        for p in _routes(cost):
            yield p, q


def pencil(grid: Grid) -> Search:
    """Try each possible row code for the standby call, deferring its entire check."""
    n = size(grid)
    choices = frozenset(range(n))
    guide = chart(grid)
    answers: set[Plan] = set()
    guesses = depth = 0

    def visit(lines: Lines, level: int, rules: tuple[Lines, ...]) -> None:
        nonlocal guesses, depth
        depth = max(depth, level)
        reduced = _propagate(lines, rules)
        if reduced is None:
            return
        open_slots = [(len(slot), k) for k, slot in enumerate(reduced) if len(slot) > 1]
        if not open_slots:
            entries = tuple(next(iter(s)) for s in reduced)
            plan = entries[:n], entries[n:]
            if len(conflicts(grid, plan)) <= 1:
                answers.add(plan)
            return
        _, k = min(open_slots)
        for a in sorted(reduced[k]):
            guesses += 1
            visit((*reduced[:k], frozenset({a}), *reduced[k + 1 :]), level + 1, rules)

    for i in range(n):
        relaxed = (*guide[: i * n], *((choices,) * n,) * n, *guide[(i + 1) * n :])
        visit((choices,) * (2 * n), 0, _cross_options(relaxed))
    return Search(frozenset(answers), guesses, depth)
