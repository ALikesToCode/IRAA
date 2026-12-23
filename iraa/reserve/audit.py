"""Replay the readable document with a dispatcher that sees one phone call at a time."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import lru_cache
from itertools import combinations, product


class Dispatcher:
    """Use school and teacher names, including the identity of a pending caller."""

    def __init__(self, document: bytes):
        desk = json.loads(document)
        self.fees: dict[str, int] = desk["fee"]
        self.rows = {s: frozenset(desk["eligible"][s]) for s in desk["schools"]}
        self.schools = frozenset(self.rows)
        self.hold: bool = desk["hold_allowed"]
        self.after = len(self.schools) - desk["calls"]
        self.finish = lru_cache(maxsize=250_000)(self._finish)

    def _finish(self, unused: frozenset[str], pool: frozenset[str], token: str) -> bool:
        # '+' is unused permission, '' means send immediately. A school name is waiting.
        left = len(unused) - self.after
        if left == 0:
            return token not in self.rows
        if len(pool) < left + int(token in self.rows):
            return False
        callers = sorted(unused, key=lambda s: (len(self.rows[s] & pool), s))
        if token not in self.rows and len(self.rows[callers[0]] & pool) >= left:
            return True
        for school in callers:
            if not self._answer(school, unused - {school}, pool, token):
                return False
        return True

    def _answer(self, school: str, rest: frozenset[str], pool: frozenset[str], token: str) -> bool:
        available = self.rows[school] & pool
        if token in self.rows:
            return any(
                a != b and self.finish(rest, pool - {a, b}, "")
                for a, b in product(sorted(available), sorted(self.rows[token] & pool))
            )
        if any(self.finish(rest, pool - {t}, token) for t in sorted(available)):
            return True
        return token == "+" and len(rest) > self.after and self.finish(rest, pool, school)

    def openings(self, roster: str) -> tuple[str, ...]:
        pool = frozenset(roster)
        result = []
        for school, row in self.rows.items():
            rest = self.schools - {school}
            valid = [t for t in sorted(row & pool) if self.finish(rest, pool - {t}, "+" if self.hold else "")]
            if self.hold and len(rest) > self.after and self.finish(rest, pool, school):
                valid.append("-")
            result.append("".join(valid))
        return tuple(result)

    def ordered(self, roster: str) -> bool:
        return self.finish(self.schools, frozenset(roster), "+" if self.hold else "")

    def _requirements(self) -> list[tuple[frozenset[str], int]]:
        # Hall's condition applied to every possible subset of callers. If two
        # sets need the same people, only the higher count can bind.
        demand: dict[frozenset[str], int] = {}
        for n in range(1, len(self.schools) - self.after + 1):
            for group in combinations(self.rows.values(), n):
                demand[frozenset().union(*group)] = n
        return sorted(demand.items(), key=lambda x: (len(x[0]) - x[1], len(x[0])))

    def hindsight(self) -> Iterator[str]:
        needed = self._requirements()
        for n in range(len(self.schools) - self.after, len(self.fees) + 1):
            for roster in combinations(sorted(self.fees), n):
                team = frozenset(roster)
                if all(len(team & offered) >= count for offered, count in needed):
                    yield "".join(roster)

    def price(self, roster: str) -> int:
        return sum(self.fees[t] for t in roster)
