"""Sample independent districts before seeing any dispatcher's decisions."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from random import Random
from string import ascii_uppercase

from ..domain import digest
from .desk import District, Plan
from .solver import Dispatch, solve, teacher_set

FORMAT = "iraa-reserve/1"
SIZES = {"town": (12, 10, 5, 3, 6), "county": (14, 12, 6, 4, 7)}


@dataclass(frozen=True)
class Assignment:
    seed: int
    size: str
    draw: int
    day: District
    hold: bool

    @property
    def name(self) -> str:
        return digest([FORMAT, self.seed, self.size, self.hold])[:16] + ".json"

    def document(self) -> bytes:
        return self.day.document(self.hold)


def teachers(day: District, mask: int) -> str:
    return "".join(t for i, t in enumerate(day.teachers) if mask >> i & 1)


def _mixed_openings(day: District, rule: Dispatch, team: int) -> bool:
    options = rule.options(team)
    waiting = any("-" in row for row in options)
    # At some school two or more booked teachers are eligible, yet exactly one
    # dispatch works and spending the hold here would forfeit the guarantee.
    roster = set(teachers(day, team))
    forced = any(
        len(row) == 1 and row != "-" and len(roster.intersection(eligible)) >= 2
        for eligible, row in zip(day.eligible, options, strict=True)
    )
    return waiting and forced


def qualifies(day: District) -> bool:
    if len(set(day.eligible)) != len(day.eligible) or set("".join(day.eligible)) != set(day.teachers):
        return False
    result = solve(day)
    direct, flexible, early = result.immediate, result.deferred, result.hindsight
    if direct.cost is None or flexible.cost is None or early.cost is None:
        return False
    return direct.cost > flexible.cost > early.cost and all(
        _mixed_openings(day, flexible, team) for team in flexible.cheapest
    )


@lru_cache(maxsize=32)
def district(seed: int, size: str) -> tuple[int, District]:
    if type(seed) is not int or size not in SIZES:
        raise ValueError("expected an integer seed and district size")
    n, m, calls, lo, hi = SIZES[size]
    rng = Random(digest([FORMAT, seed, size]))
    for draw in range(1, 101):
        rows = tuple("".join(sorted(rng.sample(ascii_uppercase[:n], rng.randint(lo, hi)))) for _ in range(m))
        day = District(tuple(rng.randint(8, 22) for _ in range(n)), rows, calls)
        if qualifies(day):
            return draw, day
    raise ValueError("no eligible district in 100 draws")


def assignments(seeds: tuple[int, ...]) -> list[Assignment]:
    if len(seeds) != 4 or any(type(n) is not int for n in seeds) or len(set(seeds)) != 4:
        raise ValueError("supply four distinct integer seeds")
    halves: list[list[Assignment]] = [[], []]
    for j, size in enumerate(SIZES):
        swap = int(digest([FORMAT, seeds, size])[0], 16) % 2
        for i, seed in enumerate(seeds[2 * j : 2 * j + 2]):
            draw, day = district(seed, size)
            for side in (0, 1):
                task = Assignment(seed, size, draw, day, bool(side))
                halves[side ^ i ^ swap].append(task)
    first, second = (sorted(half, key=lambda task: task.name) for half in halves)
    if len({task.name for task in first + second}) != 8 or len({t.day for t in first}) != 4:
        raise ValueError("repeated task")
    if first[-1].seed == second[0].seed:
        second.reverse()
    return first + second


def prune(day: District, rule: Dispatch) -> Plan:
    """Give the greedy buyer an exact feasibility check after each proposed cut."""
    roster = teacher_set(day.teachers)
    for i in sorted(range(len(day.fees)), key=lambda k: -day.fees[k]):
        smaller = roster ^ (1 << i)
        if rule.teams >> smaller & 1:
            roster = smaller
    return Plan(teachers(day, roster), "".join(row[0] for row in rule.options(roster)))


def first_available(day: District, roster: str, *, specialist: bool) -> Plan:
    """Dispatch by fee or by the number of schools a teacher can cover."""

    def key(t: str):
        cost = day.fees[day.teachers.index(t)]
        reach = sum(t in row for row in day.eligible)
        return (reach if specialist else 0, cost, t)

    return Plan(roster, "".join(min(set(row).intersection(roster), key=key) for row in day.eligible))
