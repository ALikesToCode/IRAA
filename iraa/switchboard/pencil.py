"""A pencil-and-paper search using crossed-out entries and forced moves."""

from __future__ import annotations

from dataclasses import dataclass

from .core import Chart, Grid, Plan, chart, size

type Lines = tuple[frozenset[int], ...]


@dataclass(frozen=True)
class Search:
    answers: frozenset[Plan]
    guesses: int
    depth: int


def _cross_options(guide: Chart) -> tuple[Lines, ...]:
    n = len(guide[0])
    top = tuple(guide)
    side = tuple(
        tuple(frozenset(a for a in range(n) if b in guide[i * n + a][j]) for i in range(n))
        for j in range(n)
        for b in range(n)
    )
    return top + side


def _propagate(lines: Lines, cross: tuple[Lines, ...]) -> Lines | None:
    """Discard empty slots or missing partners. Cross off forced pairs on both maps."""
    n = len(lines) // 2
    slots = list(lines)
    while True:
        before = tuple(slots)
        for start in (0, n):
            for a in range(n):
                places = [i for i in range(start, start + n) if a in slots[i]]
                if not places:
                    return None
                if len(places) == 1:
                    slots[places[0]] = frozenset({a})
            for i in range(start, start + n):
                if len(slots[i]) != 1:
                    continue
                a = next(iter(slots[i]))
                for j in range(n):
                    if i != start + j:
                        slots[start + j] -= {a}
                    slots[n - start + j] &= cross[i * n + a][j]
        if not all(slots):
            return None
        if before == tuple(slots):
            return before


def pencil(grid: Grid) -> Search:
    n = size(grid)
    cross = _cross_options(chart(grid))
    answers: set[Plan] = set()
    guesses = depth = 0

    def visit(lines: Lines, level: int) -> None:
        nonlocal guesses, depth
        depth = max(depth, level)
        reduced = _propagate(lines, cross)
        if reduced is None:
            return
        free = [(len(row), i) for i, row in enumerate(reduced) if len(row) > 1]
        if not free:
            order = tuple(next(iter(row)) for row in reduced)
            answers.add((order[:n], order[n:]))
            return
        _, i = min(free)
        for a in sorted(reduced[i]):
            guesses += 1
            visit((*reduced[:i], frozenset({a}), *reduced[i + 1 :]), level + 1)

    visit((frozenset(range(n)),) * (2 * n), 0)
    return Search(frozenset(answers), guesses, depth)
