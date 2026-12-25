"""Candidate layouts built without using participant answers."""

from __future__ import annotations

from itertools import product
from random import Random

from .core import Grid, Map, chart, index, orders, size, supports

BLOCKS = tuple(x for x in product("123", repeat=4) if len(set(x)) <= 2)


def candidate(rng: Random, n: int) -> Grid:
    p, q = rng.sample(range(n), n), rng.sample(range(n), n)
    rows = [[""] * (2 * n) for _ in range(2 * n)]
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            rows[i][j], rows[i][n + b], rows[n + a][j], rows[n + a][n + b] = rng.choice(BLOCKS)
    return tuple("".join(row) for row in rows)


def transpose(grid: Grid) -> Grid:
    return tuple("".join(x) for x in zip(*grid, strict=True))


def marginal(grid: Grid) -> tuple[int, int, Map]:
    n = size(grid)
    counts = tuple(mask.bit_count() for mask in supports(chart(grid)))
    degree = min(sum(x > 0 for x in counts[i : i + n]) for i in range(0, n * n, n))
    viable = [p for p in orders(n) if all(counts[i * n + a] for i, a in enumerate(p))]
    best = max(orders(n), key=lambda p: sum(counts[i * n + a] for i, a in enumerate(p)))
    return degree, len(viable), best


def survivors(grid: Grid) -> tuple[int, int]:
    """Discard a pairing if no entire remaining opposite map can work with it alone."""
    n = size(grid)
    links = tuple(mask for group in index(n) for mask in group)
    left, right = supports(chart(grid)), supports(chart(transpose(grid)))
    rows = cols = (1 << len(orders(n))) - 1
    while True:
        previous = rows, cols
        for link, x, y in zip(links, left, right, strict=True):
            if not x & cols:
                rows &= ~link
            if not y & rows:
                cols &= ~link
        if (rows, cols) == previous:
            return rows.bit_count(), cols.bit_count()
