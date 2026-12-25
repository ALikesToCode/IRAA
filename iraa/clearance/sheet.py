"""Ten clerks each run a single check for the school release desk."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

OPTIONS = "ABC"
ACTIONS = "IHW"
N = 10
RECORDS = 8
BUDGET = 135
PAIRS = tuple(combinations(range(RECORDS), 2))
Row = tuple[int, int, int]
Checks = tuple[Row, ...]


@dataclass(frozen=True)
class Sheet:
    actions: str
    checks: Checks

    def __post_init__(self) -> None:
        if len(self.actions) != RECORDS or set(self.actions) != set(ACTIONS):
            raise ValueError("each record needs an action, all three actions must occur")
        if len(self.checks) != N or any(
            len(row) != 3 or any(type(x) is not int or not 0 <= x < 1 << RECORDS for x in row)
            for row in self.checks
        ):
            raise ValueError("expected three eight-record checks per clerk")

    def conflicts(self) -> tuple[tuple[int, int], ...]:
        return tuple((u, v) for u, v in PAIRS if self.actions[u] != self.actions[v])

    def choices(self, i: int, u: int, v: int) -> str:
        return "".join(c for c, bits in zip(OPTIONS, self.checks[i], strict=True) if differs(bits, u, v))


def differs(bits: int, u: int, v: int) -> bool:
    return bool(((bits >> u) ^ (bits >> v)) & 1)


def price(order: str) -> int:
    return sum((10, 15, 20)[OPTIONS.index(c)] for c in order)


def distance(a: str, b: str) -> int:
    return sum(u != v for u, v in zip(a, b, strict=True))
