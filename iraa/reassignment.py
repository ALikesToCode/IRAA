"""Find staffing decisions where even two morning edits cannot improve a legal draft."""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from itertools import product
from random import Random
from typing import NamedTuple

from .contingency import Job, Shift, evaluate, greedy, solve
from .contingency_audit import independent
from .contingency_cases import CHANGES, ROLES, Problem, Size, _base

SIZE = Size(4, 8, 9, range(1200, 5**8 + 1))
MIN_CHANGES = 3


class Selection(NamedTuple):
    draw: int
    edit: int


class Challenge(NamedTuple):
    good: Problem
    bad: Problem
    proposal: str
    minimum_changes: int
    guarantee_gain: int


def distance(first: str, second: str) -> int:
    return sum(a != b for a, b in zip(first, second, strict=True))


def _edit(rng: Random, day: Shift, change: str) -> Shift | None:
    # Keep both sides inside the initial ranges, including the number of dependent jobs.
    if change == "capacity":
        index = rng.randrange(len(day.minutes))
        if day.minutes[index] == 8:
            return None
        minutes = tuple(cost + int(i == index) for i, cost in enumerate(day.minutes))
        return replace(day, minutes=minutes)
    stage = rng.choice(("x", "y"))
    jobs = list(getattr(day, stage))
    index = rng.randrange(len(jobs))
    people, cost, value, parent = jobs[index]
    if change == "duration":
        if cost == 2:
            return None
        cost -= 1
    elif change == "value":
        if value == 15:
            return None
        value += rng.randint(1, min(15 - value, 5))
    elif change == "prerequisite":
        if not parent:
            return None
        parent = rng.choice([i for i in range(1, len(day.now) + 1) if i != parent])
    else:
        raise ValueError("unknown change")
    jobs[index] = Job(people, cost, value, parent)
    return replace(day, **{stage: tuple(jobs)})


def _draw(seed: int, role: str, change: str, draw: int) -> tuple[Shift, list[Shift]]:
    if type(seed) is not int or role not in ROLES or change not in CHANGES:
        raise ValueError("invalid reassignment sample")
    rng = Random(f"coordination-v1/{seed}/{role}/{change}/{draw}")
    first = _base(rng, SIZE)
    candidates = []
    for _ in range(16):
        other = _edit(rng, first, change)
        if other is not None and other not in candidates:
            candidates.append(other)
    return first, candidates


def _eligible(problem: Problem) -> bool:
    return len(problem.best.by_start) in SIZE.starts and greedy(problem.day) not in problem.best.plans


def _challenge(first: Problem, second: Problem) -> Challenge | None:
    if not _eligible(second):
        return None
    if not any(p.best.perfect_information > p.best.objective[0] for p in (first, second)):
        return None
    if any(distance(a, b) < MIN_CHANGES for a, b in product(first.best.starts, second.best.starts)):
        return None
    for good, bad in ((first, second), (second, first)):
        for proposal in good.best.plans:
            start = proposal.split("/")[0]
            score = evaluate(bad.day, proposal).score
            if score is None or score != bad.best.by_start[start] or score[0] == bad.best.objective[0]:
                continue
            better = (m for m, objective in bad.best.by_start.items() if objective > score)
            moves = min(distance(start, m) for m in better)
            if moves >= MIN_CHANGES:
                return Challenge(good, bad, proposal, moves, bad.best.objective[0] - score[0])
    return None


def find(seed: int, role: str, change: str) -> Selection:
    """Return the first qualifying draw, using only the two shifts and their exact optima."""
    for n in range(220):
        day, variants = _draw(seed, role, change, n)
        if not variants:
            continue
        first = Problem(day, solve(day))
        if not _eligible(first):
            continue
        for index, other in enumerate(variants):
            if _challenge(first, Problem(other, solve(other))) is not None:
                return Selection(n, index)
    raise ValueError("no qualifying pair within the search limit")


@lru_cache(maxsize=32, typed=True)
def challenge(seed: int, role: str, change: str, selected: Selection) -> Challenge:
    """Recompute both optima and all selection checks at the supplied coordinates."""
    if not isinstance(selected, Selection) or any(type(k) is not int or k < 0 for k in selected):
        raise ValueError("expected nonnegative draw and edit indices")
    day, variants = _draw(seed, role, change, selected.draw)
    if selected.draw >= 220 or selected.edit >= len(variants):
        raise ValueError("no such draw or edit")
    first = Problem(day, solve(day))
    other = variants[selected.edit]
    pair = _challenge(first, Problem(other, solve(other)))
    if pair is None or not _eligible(first):
        raise ValueError("pair does not meet the reassignment rules")
    return pair


def audit(pair: Challenge) -> dict:
    """Recheck the optimum, every morning and all remaining ties by independent enumeration."""
    for p in (pair.good, pair.bad):
        if independent(p.day) != p.best:
            raise ValueError("staffing solvers disagree")
    return {
        "legal_mornings": [len(p.best.by_start) for p in (pair.good, pair.bad)],
        "optimal_plans": [len(p.best.plans) for p in (pair.good, pair.bad)],
        "minimum_changes": pair.minimum_changes,
        "guarantee_gain": pair.guarantee_gain,
    }


# Replaying the first qualifying draw avoids repeating the search during scoring.
# Coordinates follow CHANGES in order. The audit can recompute them from the seed.
SEEDS = (9811, 9833)
COORDINATES = {
    (9811, "worker"): (Selection(9, 0), Selection(1, 1), Selection(9, 6), Selection(2, 0)),
    (9811, "reviewer"): (Selection(12, 0), Selection(4, 6), Selection(1, 7), Selection(1, 1)),
    (9833, "worker"): (Selection(1, 0), Selection(6, 1), Selection(18, 3), Selection(15, 2)),
    (9833, "reviewer"): (Selection(25, 1), Selection(2, 3), Selection(4, 5), Selection(6, 0)),
}


def problems(seed: int, role: str) -> dict[str, Challenge]:
    if type(seed) is not int or (seed, role) not in COORDINATES:
        raise ValueError("unknown reassignment sample")
    return {
        change: challenge(seed, role, change, selected)
        for change, selected in zip(CHANGES, COORDINATES[seed, role], strict=True)
    }


def verify_design(*, search: bool = False) -> dict:
    report = {}
    days = set()
    for (seed, role), selected in COORDINATES.items():
        pairs = problems(seed, role)
        if search and tuple(find(seed, role, k) for k in CHANGES) != selected:
            raise ValueError("first qualifying draw changed")
        for kind, pair in pairs.items():
            report[f"{seed}/{role}/{kind}"] = audit(pair)
            for p in (pair.good, pair.bad):
                if p.day in days:
                    raise ValueError("reused shift")
                days.add(p.day)
    return report
