"""Find every roster with a winning continuation for each possible first dispatch.

Bit r in a family is set when the teacher subset encoded by r is in that family.
The only history that affects a continuation is who is still available, which
schools have called and whether a hold remains. No probabilities are needed.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations

from .desk import District, Plan


def teacher_set(roster: str) -> int:
    return sum(1 << (ord(t) - ord("A")) for t in roster)


def fee(district: District, roster: int) -> int:
    return sum(cost for index, cost in enumerate(district.fees) if roster & (1 << index))


@dataclass(frozen=True)
class Coverage:
    teams: int
    cost: int | None
    cheapest: tuple[int, ...]


@dataclass(frozen=True)
class Dispatch(Coverage):
    # For each first school, the family that can open by sending t or waiting.
    actions: tuple[dict[str, int], ...]

    def options(self, roster: int) -> tuple[str, ...]:
        return tuple("".join(t for t, group in row.items() if group >> roster & 1) for row in self.actions)

    def sample(self, district: District) -> Plan:
        if not self.cheapest:
            raise ValueError("no winning roster")
        team = self.cheapest[0]
        roster = "".join(t for i, t in enumerate(district.teachers) if team & (1 << i))
        return Plan(roster, "".join(row[0] for row in self.options(team)))


@dataclass(frozen=True)
class Solutions:
    immediate: Dispatch
    deferred: Dispatch
    hindsight: Coverage

    def policy(self, hold: bool) -> Dispatch:
        return self.deferred if hold else self.immediate


class _Families:
    def __init__(self, district: District):
        self.district = district
        self.schools = range(len(district.eligible))
        self.all = (1 << (1 << len(district.fees))) - 1
        self.shift = {t: 1 << i for i, t in enumerate(district.teachers)}
        self.present = {}
        for i, teacher in enumerate(district.teachers):
            # Alternate blocks without and with this teacher, each of length 2**i.
            width = 1 << i
            self.present[teacher] = (self.all // ((1 << width) + 1)) << width
        self.states: dict[tuple[int, bool], int] = {}

    def _send(self, after: int, teacher: str) -> int:
        # Insert a teacher in every winning team that does not already have them.
        return (after << self.shift[teacher]) & self.present[teacher]

    def _any_teacher(self, after: int, school: int) -> int:
        teams = 0
        for t in self.district.eligible[school]:
            teams |= self._send(after, t)
        return teams

    def _hold(self, seen: int, waiting: int) -> int:
        # Consult the next caller *before* assigning either of the two.
        teams = self.all
        for other in self.schools:
            if (seen >> other) & 1:
                continue
            later = self._win(seen | (1 << other), False)
            teams &= self._any_teacher(self._any_teacher(later, other), waiting)
        return teams

    def _win(self, seen: int, hold: bool) -> int:
        if seen.bit_count() == self.district.calls:
            return self.all
        if (seen, hold) in self.states:
            return self.states[seen, hold]
        teams = self.all
        for caller in self.schools:
            if seen & (1 << caller):
                continue
            new = seen | (1 << caller)
            eligible = self._any_teacher(self._win(new, hold), caller)
            if hold and new.bit_count() < self.district.calls:
                eligible |= self._hold(new, caller)
            teams &= eligible
        self.states[seen, hold] = teams
        return teams

    def _coverage(self, teams: int) -> Coverage:
        best = None
        cheapest = []
        unseen = teams
        while unseen:
            member = unseen & -unseen
            unseen ^= member
            roster = member.bit_length() - 1
            cost = fee(self.district, roster)
            if best is None or cost < best:
                best = cost
                cheapest = [roster]
            elif cost == best:
                cheapest.append(roster)
        return Coverage(teams, best, tuple(cheapest))

    def dispatch(self, hold: bool) -> Dispatch:
        choices = []
        for i, row in enumerate(self.district.eligible):
            after = self._win(1 << i, hold)
            actions = {teacher: self._send(after, teacher) for teacher in row}
            if hold and self.district.calls > 1:
                actions["-"] = self._hold(1 << i, i)
            choices.append(actions)
        answer = self._coverage(self._win(0, hold))
        return Dispatch(answer.teams, answer.cost, answer.cheapest, tuple(choices))

    def hindsight(self) -> Coverage:
        # If the whole morning were known in advance, assignment order would not matter.
        teams = self.all
        for callers in combinations(self.schools, self.district.calls):
            row = self.all
            for caller in callers:
                row = self._any_teacher(row, caller)
            teams &= row
        return self._coverage(teams)


@lru_cache(maxsize=16)
def solve(district: District) -> Solutions:
    table = _Families(district)
    result = Solutions(table.dispatch(False), table.dispatch(True), table.hindsight())
    if result.immediate.teams & ~result.deferred.teams or result.deferred.teams & ~result.hindsight.teams:
        raise AssertionError("extra information reduced the set of feasible rosters")
    return result
