"""Paired resit imports and reproducible search for diagnostic tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from random import Random
from string import ascii_uppercase

from .gradebook import BUILDS, LEARNERS, Event, Log, Solution, replay, select, solve

SEEDS = (10103, 10133)
LENGTHS = (15, 18)
EDITS = ("attempt", "revision", "mark")
# First qualifying random log and edit, indexed from zero.
PICKS = {
    (10103, 15, "attempt"): (38, 13),
    (10103, 15, "revision"): (84, 37),
    (10103, 15, "mark"): (182, 0),
    (10103, 18, "attempt"): (4, 28),
    (10103, 18, "revision"): (20, 32),
    (10103, 18, "mark"): (16, 97),
    (10133, 15, "attempt"): (12, 8),
    (10133, 15, "revision"): (15, 0),
    (10133, 15, "mark"): (117, 0),
    (10133, 18, "attempt"): (21, 10),
    (10133, 18, "revision"): (8, 26),
    (10133, 18, "mark"): (9, 20),
}


@dataclass(frozen=True)
class Import:
    log: Log
    solution: Solution

    def facts(self) -> dict:
        return {"events": [list(e) for e in self.log]}

    def goal(self, keys: str) -> dict[str, str]:
        return {"test": keys, "expected": replay(select(self.log, keys))[0]}


def _sample(seed: int, size: int, field: str, draw: int) -> Log:
    rng = Random(f"grade-import/{seed}/{field}/{size}/{draw}")
    learners = list(LEARNERS * (size // 3))
    rng.shuffle(learners)
    return tuple(
        Event(key, learner, rng.choice((1, 1, 2, 2, 3)), rng.randint(1, 4), rng.choice("--00012345678"))
        for key, learner in zip(ascii_uppercase[:size], learners, strict=True)
    )


def _changes(log: Log, field: str) -> Iterator[Log]:
    for index, row in enumerate(log):
        if field == "attempt":
            variants = [row._replace(attempt=n) for n in range(1, 4)]
        elif field == "revision":
            variants = [row._replace(revision=n) for n in range(1, 5)]
        elif field == "mark":
            variants = [row._replace(mark=m) for m in "-0123456789"]
        else:
            raise ValueError("unknown edit")
        for edited in variants:
            if edited != row:
                yield log[:index] + (edited,) + log[index + 1 :]


def _eligible(case: Import) -> bool:
    x = case.solution
    return (
        1 <= len(x.shortest) <= 12
        and len(x.shortest[0]) >= 7
        and x.detect is not None
        and x.detect < len(x.shortest[0])
        and len(set(replay(case.log))) < len(BUILDS)
    )


def _different(a: Import, b: Import) -> bool:
    # Require a substantive test change. No shortest test from one side may
    # isolate all seven builds on the other side, even at the wrong length.
    if any(len(set(s) ^ set(t)) < 4 for s, t in product(a.solution.shortest, b.solution.shortest)):
        return False
    return all(
        len(set(replay(select(case.log, seq)))) < len(BUILDS)
        for case, other in ((a, b), (b, a))
        for seq in other.solution.shortest
    )


def search(seed: int, size: int, field: str) -> tuple[int, int]:
    for draw in range(6000):
        log = _sample(seed, size, field, draw)
        a = Import(log, solve(log))
        if not _eligible(a):
            continue
        for edit, changed in enumerate(_changes(log, field)):
            b = Import(changed, solve(changed))
            if _eligible(b) and _different(a, b):
                return draw, edit
    raise ValueError("no gradebook contrast found")


@lru_cache(maxsize=len(PICKS), typed=True)
def contrast(seed: int, size: int, field: str) -> tuple[Import, Import]:
    draw, edit = PICKS[seed, size, field]
    left = _sample(seed, size, field, draw)
    right = next(rows for i, rows in enumerate(_changes(left, field)) if i == edit)
    a, b = Import(left, solve(left)), Import(right, solve(right))
    if not (_eligible(a) and _eligible(b) and _different(a, b)):
        raise ValueError("pinned import pair no longer qualifies")
    return a, b
