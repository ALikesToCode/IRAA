"""Joint dispatch plans and a search by compatible pairs of code assignments."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from itertools import permutations

type Grid = tuple[str, ...]
type Map = tuple[int, ...]
type Plan = tuple[Map, Map]
type Chart = tuple[tuple[frozenset[int], ...], ...]


def size(grid: Grid) -> int:
    n, odd = divmod(len(grid), 2)
    if odd or not 2 <= n <= 7 or any(len(row) != 2 * n or not set(row) <= set("123") for row in grid):
        raise ValueError("expected a square with two equal banks on each axis")
    return n


def chart(grid: Grid) -> Chart:
    """For each row pair i,a, list usable column partners b at each j."""
    n = size(grid)
    return tuple(
        tuple(
            frozenset(
                b
                for b in range(n)
                if len({grid[i][j], grid[n + a][j], grid[i][n + b], grid[n + a][n + b]}) < 3
            )
            for j in range(n)
        )
        for i in range(n)
        for a in range(n)
    )


def conflicts(grid: Grid, plan: Plan) -> frozenset[tuple[int, int]]:
    n = size(grid)
    rows, columns = plan
    if any(sorted(p) != list(range(n)) for p in plan):
        raise ValueError("each map must use every partner exactly once")
    guide = chart(grid)
    return frozenset(
        (i, j) for i, a in enumerate(rows) for j, b in enumerate(columns) if b not in guide[i * n + a][j]
    )


@lru_cache(maxsize=6)
def orders(n: int) -> tuple[Map, ...]:
    return tuple(permutations(range(n)))


@lru_cache(maxsize=6)
def index(n: int) -> tuple[tuple[int, ...], ...]:
    """A bit for every complete column map containing the specified pairing."""
    masks = [[0] * n for _ in range(n)]
    for k, order in enumerate(orders(n)):
        bit = 1 << k
        for j, b in enumerate(order):
            masks[j][b] |= bit
    return tuple(tuple(group) for group in masks)


def supports(guide: Chart) -> tuple[int, ...]:
    n = len(guide[0])
    complete = (1 << len(orders(n))) - 1
    masks = index(n)
    possible = []
    for row in guide:
        alive = complete
        for j, allowed in enumerate(row):
            # At a fixed position these bitsets are disjoint.
            alive &= sum(masks[j][b] for b in allowed)
        possible.append(alive)
    return tuple(possible)


def solutions(grid: Grid) -> Iterator[Plan]:
    n = size(grid)
    legal = supports(chart(grid))
    maps = orders(n)
    for p in maps:
        live = (1 << len(maps)) - 1
        for i, a in enumerate(p):
            live &= legal[i * n + a]
            if not live:
                break
        while live:
            bit = live & -live
            yield p, maps[bit.bit_length() - 1]
            live ^= bit
