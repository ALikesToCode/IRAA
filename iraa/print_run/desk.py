"""Plan which register to consult and what the district can safely print."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from string import ascii_lowercase, ascii_uppercase

STOP = "print"
type Rule = str | tuple[str, Rule, Rule]


@dataclass(frozen=True)
class Press:
    window: int
    costs: tuple[int, ...]
    batches: tuple[tuple[int, int], ...]
    records: tuple[tuple[str, str], ...]

    def __post_init__(self):
        if not (1 <= len(self.costs) <= 12 and 1 <= len(self.batches) <= 14 and 2 <= len(self.records) <= 40):
            raise ValueError("unexpected numbers of checks, batches or records")
        numbers = [self.window, *self.costs, *(v for row in self.batches for v in row)]
        if any(type(n) is not int or n < 1 for n in numbers) or any(len(row) != 2 for row in self.batches):
            raise ValueError("expected positive times and student counts")
        if len(dict(self.records)) != len(self.records):
            raise ValueError("expected distinct register readings")
        for readings, permitted in self.records:
            if len(readings) != len(self.costs) or set(readings) - {"0", "1"}:
                raise ValueError("invalid readings")
            if not self.valid(permitted):
                raise ValueError("invalid batch list")

    @property
    def checks(self) -> str:
        return ascii_uppercase[: len(self.costs)]

    @property
    def labels(self) -> str:
        return ascii_lowercase[: len(self.batches)]

    def valid(self, names: str) -> bool:
        return len(names) == len(set(names)) and set(names) <= set(self.labels)

    def facts(self) -> dict:
        return {
            "minutes": self.window,
            "checks": dict(zip(self.checks, self.costs, strict=True)),
            "batches": {k: [m, n] for k, (m, n) in zip(self.labels, self.batches, strict=True)},
            "records": [list(row) for row in self.records],
        }


@dataclass(frozen=True)
class Choice:
    students: int
    rule: Rule
    # Keep the values of all available first moves to diagnose losses, including ties.
    moves: dict[str, int]

    @property
    def best(self) -> set[str]:
        return {k for k, v in self.moves.items() if v == self.students}


class Planner:
    """A state contains all records still possible and the minutes left on the press."""

    def __init__(self, press: Press):
        self.press = press
        self.all = (1 << len(press.records)) - 1
        self.yes = {
            key: sum(1 << i for i, (bits, _) in enumerate(press.records) if bits[j] == "1")
            for j, key in enumerate(press.checks)
        }
        self.allowed = tuple(
            sum(1 << j for j, k in enumerate(press.labels) if k in names) for _, names in press.records
        )
        # Cache only within a task. A batch of districts must not retain old search trees.
        self._select = cache(self._batch)
        self._common = cache(self._intersection)
        self.at = cache(self._choose)

    def _intersection(self, possible: int) -> int:
        shared = (1 << len(self.press.labels)) - 1
        while possible:
            bit = possible & -possible
            shared &= self.allowed[bit.bit_length() - 1]
            possible ^= bit
        return shared

    def _batch(self, allowed: int, minutes: int) -> tuple[int, str]:
        if not allowed:
            return 0, ""
        bit = allowed & -allowed
        j = bit.bit_length() - 1
        cost, value = self.press.batches[j]
        skip = self._select(allowed ^ bit, minutes)
        if cost > minutes:
            return skip
        earned, rest = self._select(allowed ^ bit, minutes - cost)
        return max(skip, (earned + value, self.press.labels[j] + rest))

    def stop(self, possible: int, minutes: int) -> tuple[int, str]:
        count, names = self._select(self._common(possible), minutes)
        return count * possible.bit_count(), names or "-"

    def splits(self, possible: int, minutes: int):
        for key, cost in zip(self.press.checks, self.press.costs, strict=True):
            yes = possible & self.yes[key]
            no = possible ^ yes
            if no and yes and cost <= minutes:
                yield key, no, yes, minutes - cost

    def _choose(self, possible: int, minutes: int) -> Choice:
        total, names = self.stop(possible, minutes)
        rule: Rule = names
        options = {STOP: total}
        for key, no, yes, left in self.splits(possible, minutes):
            first, second = self.at(no, left), self.at(yes, left)
            value = first.students + second.students
            options[key] = value
            if value > total:
                total = value
                rule = (key, first.rule, second.rule)
        return Choice(total, rule, options)

    def optimum(self) -> Choice:
        return self.at(self.all, self.press.window)
