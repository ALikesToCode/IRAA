"""Check the staffing solver by joining independently enumerated morning and afternoon shifts."""

from __future__ import annotations

from itertools import product
from typing import NamedTuple

from .contingency import Jobs, Minutes, Shift, Solution
from .contingency_cases import CHANGES, LEVELS, ROLES, contrast


class Option(NamedTuple):
    letters: str
    points: int
    used: Minutes


def _options(shift: Shift, rows: Jobs):
    for code in product(*(job.allowed + "-" for job in rows)):
        used = [0] * len(shift.minutes)
        points = 0
        for job, person in zip(rows, code, strict=True):
            if person == "-":
                continue
            i = shift.people.index(person)
            used[i] += job.minutes
            if used[i] > shift.minutes[i]:
                break
            points += job.points
        else:
            yield Option("".join(code), points, tuple(used))


class Afternoon:
    """A bit represents one complete afternoon. Intersections apply all morning restrictions."""

    def __init__(self, shift: Shift, jobs: Jobs) -> None:
        self.options = sorted(_options(shift, jobs), key=lambda x: -x.points)
        self._all = (1 << len(self.options)) - 1
        self.over = {}
        self.forbidden = {}

        # Build bytes before converting to a bit set to avoid repeated large integer shifts.
        def mask(predicate):
            bits = bytearray((len(self.options) + 7) // 8)
            for bit, opt in enumerate(self.options):
                if predicate(opt):
                    bits[bit // 8] |= 1 << (bit % 8)
            return int.from_bytes(bits, "little")

        for person, minutes in enumerate(shift.minutes):
            for used in range(minutes + 1):
                self.over[person, used] = mask(lambda o, i=person, free=minutes - used: o.used[i] > free)
        for index in {job.parent - 1 for job in jobs if job.parent}:
            children = [j for j, job in enumerate(jobs) if job.parent == index + 1]
            for owner in shift.people + "-":
                self.forbidden[index, owner] = mask(
                    lambda o, person=owner, rows=children: any(
                        o.letters[j] != "-" and person in ("-", o.letters[j]) for j in rows
                    )
                )

    def compatible(self, morning: Option) -> tuple[int, list[str]]:
        choices = self._all
        for i, used in enumerate(morning.used):
            choices &= ~self.over[i, used]
        for i, owner in enumerate(morning.letters):
            choices &= ~self.forbidden.get((i, owner), 0)
        # Leaving every afternoon job undone is always feasible.
        top = self.options[(choices & -choices).bit_length() - 1].points
        winners = []
        while choices:
            bit = choices & -choices
            option = self.options[bit.bit_length() - 1]
            if option.points != top:
                break
            winners.append(option.letters)
            choices ^= bit
        return morning.points + top, winners


def independent(shift: Shift) -> Solution:
    first, second = Afternoon(shift, shift.x), Afternoon(shift, shift.y)
    by_start = {}
    winners = []
    high = (-1, -1)
    high_x = high_y = 0
    for start in _options(shift, shift.now):
        x, choices_x = first.compatible(start)
        y, choices_y = second.compatible(start)
        high_x = max(x, high_x)
        high_y = max(y, high_y)
        key = (min(x, y), x + y)
        by_start[start.letters] = key
        if key > high:
            high = key
            winners.clear()
        if key == high:
            winners.extend(f"{start.letters}/{a}/{b}" for a, b in product(choices_x, choices_y))
    return Solution(high, tuple(sorted(winners)), by_start, min(high_x, high_y))


def audit(seed: int) -> dict:
    """Verify every optimum and the fixability of the proposal before running the study."""
    report = {}
    seen = set()
    for role, level in product(ROLES, LEVELS):
        count = 0
        exposed = 0
        sizes = []
        for change in CHANGES:
            good, bad, proposal = contrast(seed, level, change, role)
            for problem in (good, bad):
                expected = independent(problem.day)
                if problem.day in seen or expected != problem.best:
                    raise ValueError("duplicate shift or solver disagreement")
                seen.add(problem.day)
                sizes.append(len(expected.by_start))
                exposed += int(expected.perfect_information > expected.objective[0])
                count += len(expected.plans)
            if proposal not in good.best.plans or good.best.starts & bad.best.starts:
                raise ValueError("invalid shared proposal")
            prefix, left, right = proposal.split("/")
            morning = next(x for x in _options(bad.day, bad.day.now) if x.letters == prefix)
            for jobs, tail in ((bad.day.x, left), (bad.day.y, right)):
                if tail not in Afternoon(bad.day, jobs).compatible(morning)[1]:
                    raise ValueError("fixable without changing the morning")
        report[f"{role}-{level}"] = {
            "shifts": len(sizes),
            "min_starts": min(sizes),
            "max_starts": max(sizes),
            "optimal_plans": count,
            "cost_of_commitment": exposed,
        }
    return report
