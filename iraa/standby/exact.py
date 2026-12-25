"""Two desks can reserve their single direct call for one pair of codes."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import combinations

from ..switchboard.core import Chart, Grid, Plan, chart, index, orders, size
from ..switchboard.sample import transpose

type Budget = tuple[int, int]


def combine(first: Budget, second: Budget) -> Budget:
    """Intersect candidate sets while charging at most one call across both."""
    free, used = first
    other, once = second
    return free & other, (free & once) | (used & other)


def allowances(guide: Chart) -> tuple[Budget, ...]:
    """A bit per opposite map, split by whether a row pairing needs a call."""
    n = len(guide[0])
    full = (1 << len(orders(n))) - 1
    masks = index(n)
    parts = []
    for fields in guide:
        available = full, 0
        for j, allowed in enumerate(fields):
            clear = sum(masks[j][k] for k in allowed)
            available = combine(available, (clear, full ^ clear))
        parts.append(available)
    return tuple(parts)


def solutions(grid: Grid) -> Iterator[Plan]:
    n = size(grid)
    options = allowances(chart(grid))
    maps = orders(n)
    full = (1 << len(maps)) - 1
    for p in maps:
        live = full, 0
        for i, a in enumerate(p):
            live = combine(live, options[i * n + a])
            if live == (0, 0):
                break
        remaining = live[0] | live[1]
        while remaining:
            bit = remaining & -remaining
            yield p, maps[bit.bit_length() - 1]
            remaining ^= bit


def _either(budget: Budget) -> int:
    return budget[0] | budget[1]


def survivors(grid: Grid) -> tuple[int, int]:
    """Cross out maps with one or two links that no surviving opposite map can serve."""
    n = size(grid)
    right = allowances(chart(grid))
    left = allowances(chart(transpose(grid)))
    links = [bits for group in index(n) for bits in group]
    edges = [(s, _either(x), _either(y)) for s, x, y in zip(links, right, left, strict=True)]
    for i, j in combinations(range(n * n), 2):
        joint = links[i] & links[j]
        if joint:
            edges.append((joint, _either(combine(right[i], right[j])), _either(combine(left[i], left[j]))))
    rows = cols = (1 << len(orders(n))) - 1
    while True:
        before = rows, cols
        for joint, forward, reverse in edges:
            if not forward & cols:
                rows &= ~joint
            if not reverse & rows:
                cols &= ~joint
        if before == (rows, cols):
            return rows.bit_count(), cols.bit_count()
