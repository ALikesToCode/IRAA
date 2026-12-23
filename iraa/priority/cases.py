"""Pair schools that differ by a single additional eligibility."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from random import Random
from string import ascii_uppercase

from ..domain import digest
from .desk import District
from .mark import winners
from .solver import LimitsExceeded, Search

FORMAT = "iraa-priority/1"
SIZES = {"town": (9, 12, 6), "county": (10, 14, 6)}


@dataclass(frozen=True)
class Assignment:
    seed: int
    size: str
    draw: int
    day: District
    added: bool

    @property
    def name(self) -> str:
        return digest([FORMAT, self.seed, self.size, self.added])[:16] + ".json"

    def document(self) -> bytes:
        return self.day.document()


def _qualifies(day: District) -> bool:
    try:
        valid = winners(day)
    except LimitsExceeded:
        return False
    return bool(valid) and day.teachers not in valid


def _revision(day: District, rng: Random) -> District | None:
    edits = []
    for i, row in enumerate(day.eligible):
        for teacher in day.teachers:
            revised_row = "".join(sorted(row + teacher))
            if teacher not in row and revised_row not in day.eligible:
                edits.append((i, revised_row))
    rng.shuffle(edits)
    for i, row in edits:
        revised = District(day.staff, (*day.eligible[:i], row, *day.eligible[i + 1 :]), day.calls)
        check = Search(revised)
        if any(check.safe(p) for p in winners(day)):
            continue
        if _qualifies(revised):
            return revised
    return None


@lru_cache(maxsize=16, typed=True)
def pair(seed: int, size: str) -> tuple[int, District, District]:
    if type(seed) is not int or size not in SIZES:
        raise ValueError("expected an integer seed and district size")
    staff, schools, calls = SIZES[size]
    rng = Random(digest([FORMAT, seed, size]))
    teachers = ascii_uppercase[:staff]
    for draw in range(1, 501):
        rows = tuple(
            "".join(sorted(rng.sample(teachers, rng.choice((3, 4, 4, 5, 5, 6))))) for _ in range(schools)
        )
        if len(set(rows)) < schools or any(sum(t in row for row in rows) < 2 for t in teachers):
            continue
        day = District(staff, rows, calls)
        if _qualifies(day) and (revision := _revision(day, rng)) is not None:
            return draw, day, revision
    raise ValueError("no eligible pair in 500 draws")


def assignments(seeds: tuple[int, ...]) -> list[Assignment]:
    if len(seeds) != 4 or any(type(n) is not int for n in seeds) or len(set(seeds)) != 4:
        raise ValueError("supply four distinct integer seeds")
    halves: list[list[Assignment]] = [[], []]
    for j, size in enumerate(SIZES):
        swap = int(digest([FORMAT, seeds, size])[0], 16) % 2
        for i, seed in enumerate(seeds[2 * j : 2 * j + 2]):
            draw, original, revised = pair(seed, size)
            for side, day in enumerate((original, revised)):
                halves[side ^ i ^ swap].append(Assignment(seed, size, draw, day, bool(side)))
    first, second = (sorted(half, key=lambda task: task.name) for half in halves)
    if len({t.name for t in first + second}) != 8 or len({t.day for t in first + second}) != 8:
        raise ValueError("repeated task")
    if first[-1].seed == second[0].seed:
        second.reverse()
    return first + second
