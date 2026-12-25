"""A second search starts from a bay's working trips, without reading the clerk's chart."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import permutations

from .core import Grid, Map, Plan, size


def replay(grid: Grid, plan: Plan) -> frozenset[tuple[int, int]]:
    n = size(grid)
    if not all(len(x) == n and set(x) == set(range(n)) for x in plan):
        raise ValueError("incomplete maps")
    p, q = plan
    available = {(i, j): set("123") for i in range(n) for j in range(n)}
    for r, row in enumerate(grid):
        for c, closed in enumerate(row):
            i = r if r < n else p.index(r - n)
            j = c if c < n else q.index(c - n)
            available[i, j].discard(closed)
    return frozenset(k for k, options in available.items() if not options)


def _routes(remain: tuple[int, ...], used: int = 0) -> Iterator[Map]:
    if not remain:
        yield ()
        return
    candidates = remain[0] & ~used
    while candidates:
        bit = candidates & -candidates
        candidates -= bit
        for rest in _routes(remain[1:], used | bit):
            yield (bit.bit_length() - 1, *rest)


def _row_mask(grid: Grid, left: int, right: int, first: int) -> int:
    """Which partners of this row leave at least one working bay at both columns?"""
    n = len(grid) // 2
    partners = 0
    for bay in "123":
        if bay in (grid[first][left], grid[first][right]):
            continue
        for a, other in enumerate(grid[n:]):
            if bay not in (other[left], other[right]):
                partners |= 1 << a
    return partners


def alternate(grid: Grid) -> Iterator[Plan]:
    n = size(grid)
    masks = [[tuple(_row_mask(grid, j, n + b, i) for i in range(n)) for b in range(n)] for j in range(n)]
    for q in permutations(range(n)):
        choices = [(1 << n) - 1] * n
        for j, b in enumerate(q):
            for i, allowed in enumerate(masks[j][b]):
                choices[i] &= allowed
            if not all(choices):
                break
        else:
            for p in _routes(tuple(choices)):
                yield p, q
