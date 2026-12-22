"""Two-stage staffing decisions and direct evaluation of a submitted plan."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from itertools import product
from typing import NamedTuple

PEOPLE = "ABCD"
HOLD = "-"
type Minutes = tuple[int, ...]
type Objective = tuple[int, int]


class Job(NamedTuple):
    allowed: str
    minutes: int
    points: int
    parent: int


type Jobs = tuple[Job, ...]


@dataclass(frozen=True)
class Shift:
    minutes: Minutes
    now: Jobs
    x: Jobs
    y: Jobs

    def __post_init__(self) -> None:
        if not 1 <= len(self.minutes) <= len(PEOPLE) or any(
            type(n) is not int or n < 0 for n in self.minutes
        ):
            raise ValueError("invalid minute allowances")
        for rows, last in ((self.now, 0), (self.x, len(self.now)), (self.y, len(self.now))):
            if not rows:
                raise ValueError("each stage needs at least one job")
            for job in rows:
                if (
                    not job.allowed
                    or set(job.allowed) - set(self.people)
                    or len(set(job.allowed)) != len(job.allowed)
                ):
                    raise ValueError("invalid staffing options")
                if any(type(n) is not int or n < 1 for n in (job.minutes, job.points)):
                    raise ValueError("expected positive minutes and points")
                if type(job.parent) is not int or not 0 <= job.parent <= last:
                    raise ValueError("invalid prerequisite")

    @property
    def people(self) -> str:
        return PEOPLE[: len(self.minutes)]

    def facts(self) -> dict:
        return {"minutes": self.minutes, "now": self.now, "X": self.x, "Y": self.y}

    @classmethod
    def from_facts(cls, facts: dict) -> Shift:
        def jobs(stage: str) -> Jobs:
            return tuple(Job(*item) for item in facts[stage])

        return cls(tuple(facts["minutes"]), jobs("now"), jobs("X"), jobs("Y"))


def objective(x: int, y: int) -> Objective:
    return min(x, y), x + y


def _debit(left: Minutes, person: str, cost: int) -> Minutes:
    i = PEOPLE.index(person)
    return left[:i] + (left[i] - cost,) + left[i + 1 :]


def _eligible(job: Job, prefix: str) -> str:
    if not job.parent:
        return job.allowed
    owner = prefix[job.parent - 1]
    return "" if owner == HOLD else job.allowed.replace(owner, "")


def _openings(
    rows: Jobs, left: Minutes, start: str = "", points: int = 0
) -> Iterator[tuple[str, Minutes, int]]:
    if len(rows) == len(start):
        yield start, left, points
        return
    job = rows[len(start)]
    yield from _openings(rows, left, start + HOLD, points)
    for person in job.allowed:
        if left[PEOPLE.index(person)] >= job.minutes:
            yield from _openings(rows, _debit(left, person, job.minutes), start + person, points + job.points)


def _continuations(rows: Jobs):
    # Memoize only the still relevant eligibility constraints, even across distinct openings.
    @cache
    def best(options: tuple[str, ...], left: Minutes) -> tuple[int, tuple[str, ...]]:
        if not options:
            return 0, ("",)
        i = len(rows) - len(options)
        job = rows[i]
        high, tails = best(options[1:], left)
        choices = [HOLD + tail for tail in tails]
        for person in options[0]:
            if left[PEOPLE.index(person)] < job.minutes:
                continue
            value, tails = best(options[1:], _debit(left, person, job.minutes))
            total = value + job.points
            if total > high:
                choices.clear()
                high = total
            if total == high:
                choices.extend(person + tail for tail in tails)
        return high, tuple(choices)

    return best


@dataclass(frozen=True)
class Solution:
    objective: Objective
    plans: tuple[str, ...]
    by_start: dict[str, Objective]
    # Best guaranteed points if the dispatcher could see the outcome before committing.
    perfect_information: int

    @property
    def starts(self) -> set[str]:
        return {plan.split("/")[0] for plan in self.plans}


def solve(shift: Shift) -> Solution:
    """Keep every optimum. Improving either continuation strictly improves the two-part objective."""
    branches = [(rows, _continuations(rows)) for rows in (shift.x, shift.y)]
    high = (-1, -1)
    winners: list[str] = []
    possible = [0, 0]
    by_start = {}
    for start, left, points in _openings(shift.now, shift.minutes):
        (x, first), (y, second) = [
            best(tuple(_eligible(job, start) for job in rows), left) for rows, best in branches
        ]
        possible[0] = max(possible[0], points + x)
        possible[1] = max(possible[1], points + y)
        score = objective(points + x, points + y)
        by_start[start] = score
        if score > high:
            high = score
            winners.clear()
        if score == high:
            winners.extend(f"{start}/{a}/{b}" for a, b in product(first, second))
    for _, best in branches:
        best.cache_clear()
    return Solution(high, tuple(sorted(winners)), by_start, min(possible))


def greedy(shift: Shift) -> str:
    """Fill the highest-value rows first, with the first eligible person who has time."""

    def assign(rows: Jobs, start: str, left: Minutes) -> tuple[str, Minutes]:
        plan = [HOLD] * len(rows)
        for index in sorted(range(len(rows)), key=lambda i: -rows[i].points):
            job = rows[index]
            for person in _eligible(job, start):
                if left[PEOPLE.index(person)] >= job.minutes:
                    plan[index] = person
                    left = _debit(left, person, job.minutes)
                    break
        return "".join(plan), left

    prefix, spare = assign(shift.now, "", shift.minutes)
    return "/".join([prefix, assign(shift.x, prefix, spare)[0], assign(shift.y, prefix, spare)[0]])


@dataclass(frozen=True)
class Evaluation:
    errors: tuple[str, ...]
    totals: tuple[int, int] | None

    @property
    def score(self) -> Objective | None:
        return objective(*self.totals) if self.totals is not None else None


def evaluate(shift: Shift, plan: str) -> Evaluation:
    """Replay the actual assignments separately from the optimization search."""
    parts = plan.split("/")
    stages = (shift.now, shift.x, shift.y)
    if len(parts) != 3 or any(
        len(letters) != len(rows) or set(letters) - set(shift.people + HOLD)
        for rows, letters in zip(stages, parts, strict=True)
    ):
        return Evaluation(("format",), None)

    errors = []

    def charge(rows: Jobs, letters: str, left: list[int]) -> int:
        points = 0
        for job, person in zip(rows, letters, strict=True):
            if person == HOLD:
                continue
            if person not in job.allowed:
                errors.append("unqualified")
            if job.parent:
                first = parts[0][job.parent - 1]
                if first == HOLD:
                    errors.append("missing_parent")
                elif first == person:
                    errors.append("self_review")
            index = shift.people.index(person)
            left[index] -= job.minutes
            if left[index] < 0:
                errors.append("overbooked")
            points += job.points
        return points

    remaining = list(shift.minutes)
    before = charge(shift.now, parts[0], remaining)
    x = before + charge(shift.x, parts[1], remaining.copy())
    y = before + charge(shift.y, parts[2], remaining.copy())
    return Evaluation(tuple(errors), None if errors else (x, y))
