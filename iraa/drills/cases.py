"""Paired rehearsal jobs separated by a single change in teacher eligibility."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import factorial
from random import Random

from ..domain import digest
from ..priority.desk import District
from ..priority.solver import LimitsExceeded, Search
from .search import Menu
from .task import Checklist, document, mark

FORMAT = "iraa-drills/1"


@dataclass(frozen=True)
class Assignment:
    seed: int
    draw: int
    added: bool
    day: District
    solution: Checklist
    safe: int
    greedy: int
    rare: int

    @property
    def name(self) -> str:
        return digest([FORMAT, self.seed, self.added])[:16] + ".json"

    def document(self) -> bytes:
        return document(self.day)

    def control(self) -> dict:
        if not mark(self.day, self.solution.raw())["verified"]:
            raise ValueError("the simulated clerk rejected the reference")
        return {
            "seed": self.seed,
            "draw": self.draw,
            "side": int(self.added),
            "safe": self.safe,
            "minimum": len(self.solution.drills),
            "greedy": self.greedy,
            "rare_first": self.rare,
        }


def _select(day: District, seed: int, draw: int, added: bool) -> Assignment | None:
    try:
        safe = Search(day).lists(limit=250)
    except LimitsExceeded:
        return None
    if not safe or day.teachers in safe:
        return None
    menu = Menu(day)
    if menu.unsafe.bit_count() + len(safe) != factorial(day.staff):
        raise ValueError("disagreement on unsafe lists")
    answer = menu.certificate()
    if not answer or len(answer.drills) < 4:
        return None
    greedy = len(menu.greedy(rare_first=False))
    rare = len(menu.greedy(rare_first=True))
    if min(greedy, rare) <= len(answer.drills):
        return None
    return Assignment(seed, draw, added, day, answer, len(safe), greedy, rare)


def _district(rng: Random) -> District:
    rows = []
    for _ in range(100):
        row = "".join(sorted(rng.sample("ABCDEFG", rng.choice((2, 3, 3, 4, 4, 5)))))
        if row not in rows:
            rows.append(row)
        if len(rows) == 8:
            return District(7, tuple(rows), 5)
    raise ValueError("could not draw eight distinct school lists")


def _revisions(day: District, rng: Random) -> list[District]:
    revisions = []
    for i, row in enumerate(day.eligible):
        for teacher in day.teachers:
            revised = "".join(sorted(row + teacher))
            if teacher not in row and revised not in day.eligible:
                rows = (*day.eligible[:i], revised, *day.eligible[i + 1 :])
                revisions.append(District(day.staff, rows, day.calls))
    rng.shuffle(revisions)
    return revisions


@lru_cache(maxsize=32)
def pair(seed: int) -> tuple[Assignment, Assignment]:
    rng = Random(seed)
    for draw in range(1, 501):
        day = _district(Random(rng.getrandbits(48)))
        original = _select(day, seed, draw, False)
        if not original:
            continue
        for revised in _revisions(day, rng):
            partner = _select(revised, seed, draw, True)
            if partner and len(original.solution.drills) != len(partner.solution.drills):
                return original, partner
    raise ValueError("no eligible pair within 500 draws")


def assignments(seeds: tuple[int, ...]) -> list[Assignment]:
    if not seeds or any(type(s) is not int or s < 0 for s in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("expected distinct nonnegative seeds")
    tasks = [pair(s)[(i + half) % 2] for half in (0, 1) for i, s in enumerate(seeds)]
    if len({t.name for t in tasks}) != len(tasks) or len({t.document() for t in tasks}) != len(tasks):
        raise ValueError("repeated assignment")
    return tasks
