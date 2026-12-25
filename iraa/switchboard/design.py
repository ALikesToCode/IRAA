"""Filter paired layouts by known shortcuts and a reproducible pencil search."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random

from .core import Grid, Plan, conflicts, size, solutions
from .independent import alternate, replay
from .pencil import pencil
from .sample import candidate, marginal, survivors, transpose
from .trial import brief

SIZES = (7, 7, 7, 7)


@dataclass(frozen=True)
class District:
    free: Grid
    extra: Grid
    attempt: int


def _meets(grid: Grid, expected: int) -> bool:
    other = transpose(grid)
    if (
        any(len(set(x)) < 3 for x in grid + other)
        or len(set(grid)) != len(grid)
        or len(set(other)) != len(other)
    ):
        return False
    if min(survivors(grid)) < 10:
        return False
    proof = pencil(grid)
    if len(proof.answers) != expected or not (40 <= proof.guesses <= 95) or proof.depth > 7:
        return False
    if len(brief(grid).encode()) >= 4000:
        return False
    a, rows, p = marginal(grid)
    b, cols, q = marginal(other)
    if min(a, b) < 3 or min(rows, cols) < 90:
        return False
    if len(conflicts(grid, (p, q))) < 3:
        return False
    check(grid, proof.answers)
    return True


def check(grid: Grid, answers: frozenset[Plan]) -> None:
    if answers != set(solutions(grid)) or answers != set(alternate(grid)):
        raise ValueError("layout searches disagree")
    if any(conflicts(grid, plan) or replay(grid, plan) for plan in answers):
        raise ValueError("bad witness")


def changes(grid: Grid, rng: Random) -> list[Grid]:
    edits = [(i, j, c) for i, row in enumerate(grid) for j, b in enumerate(row) for c in "123" if b != c]
    rng.shuffle(edits)
    return [(*grid[:i], grid[i][:j] + c + grid[i][j + 1 :], *grid[i + 1 :]) for i, j, c in edits]


def draw(key: int, n: int) -> District:
    rng = Random(key)
    for attempt in range(1, 5001):
        grid = candidate(rng, n)
        if not _meets(grid, 1):
            continue
        for changed in changes(grid, rng):
            if _meets(changed, 0):
                return District(grid, changed, attempt)
    raise ValueError("no qualifying district")


def difference(a: Grid, b: Grid) -> int:
    if size(a) != size(b):
        raise ValueError("different banks")
    return sum(x != y for row, col in zip(a, b, strict=True) for x, y in zip(row, col, strict=True))
