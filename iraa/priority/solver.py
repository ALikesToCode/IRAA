"""Find every safe priority list by pruning prefixes with an unavoidable failure."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from itertools import combinations

from .desk import District

type Threat = tuple[int, tuple[tuple[int, int], ...]]


def _bits(mask: int) -> Iterator[int]:
    while mask:
        low = mask & -mask
        yield low
        mask ^= low


@lru_cache(maxsize=100_000)
def _distinct(choices: tuple[int, ...]) -> bool:
    """Can every busy teacher have a different earlier caller?"""
    if not choices[0]:
        return False
    rows = sorted(choices, key=int.bit_count)

    def assign(i: int, taken: int) -> bool:
        if i == len(rows):
            return True
        return any(assign(i + 1, taken | bit) for bit in _bits(rows[i] & ~taken))

    return assign(0, 0)


class LimitsExceeded(Exception):
    """Skip this candidate during sampling. This says nothing about feasibility."""


class Search:
    def __init__(self, day: District):
        self.teachers = day.teachers
        self.all = (1 << day.staff) - 1
        rows = [sum(1 << self.teachers.index(t) for t in row) for row in day.eligible]
        callers = {t: sum(1 << i for i, row in enumerate(rows) if row & t) for t in _bits(self.all)}
        self.reach = [0]
        for mask in range(1, self.all + 1):
            low = mask & -mask
            self.reach.append(self.reach[mask ^ low] | callers[low])
        self.by_teacher: dict[int, list[Threat]] = {t: [] for t in callers}
        for i, row in enumerate(rows):
            for extra in range(day.calls - row.bit_count()):
                for group in combinations(_bits(self.all ^ row), extra):
                    busy = row | sum(group)
                    choices = tuple((t, callers[t] & ~(1 << i)) for t in _bits(busy))
                    if all(options for _, options in choices):
                        for t, _ in choices:
                            self.by_teacher[t].append((self.all ^ busy, choices))

    def _dead(self, latest: int, earlier: list[int]) -> bool:
        # An outsider stays free throughout. A teacher can be spent only on a
        # school where no earlier outsider outranks that teacher. For an
        # unplaced teacher assume every outsider goes first. If even these
        # restricted choices suffice, every completion of the prefix loses.
        for outside, choices in self.by_teacher[latest]:
            offers = tuple(sorted(schools & ~self.reach[earlier[t] & outside] for t, schools in choices))
            if _distinct(offers):
                return True
        return False

    def safe(self, priority: str) -> bool:
        if sorted(priority) != list(self.teachers):
            raise ValueError("expected a teacher permutation")
        earlier = [self.all] * (self.all + 1)
        used = 0
        for letter in priority:
            bit = 1 << self.teachers.index(letter)
            earlier[bit] = used
            if self._dead(bit, earlier):
                return False
            used |= bit
        return True

    def lists(self, *, limit: int | None = None, budget: int | None = None) -> tuple[str, ...]:
        """Return only an exhaustive result. Raise on either sampling limit."""
        earlier = [self.all] * (self.all + 1)
        winners: list[str] = []
        visited = 0

        def visit(prefix: str, available: int) -> None:
            nonlocal visited
            if not available:
                winners.append(prefix)
                if limit is not None and len(winners) > limit:
                    raise LimitsExceeded
                return
            for bit in _bits(available):
                visited += 1
                if budget is not None and visited > budget:
                    raise LimitsExceeded
                earlier[bit] = self.all ^ available
                # Only threats containing this newly placed teacher changed.
                if not self._dead(bit, earlier):
                    visit(prefix + self.teachers[bit.bit_length() - 1], available ^ bit)
                earlier[bit] = self.all

        visit("", self.all)
        return tuple(winners)
