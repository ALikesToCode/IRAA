"""A register is one five-bit absence mask per teacher. Zero means present throughout."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

DAYS = "ABCDE"
PAIRS = tuple(combinations(range(5), 2))
Register = tuple[int, ...]


@dataclass(frozen=True)
class Sheet:
    size: int
    daily: tuple[int, ...]
    both: tuple[int, ...]

    def __post_init__(self) -> None:
        if type(self.size) is not int or not 1 <= self.size <= 20:
            raise ValueError("expected one through twenty teachers")
        if type(self.daily) is not tuple or type(self.both) is not tuple:
            raise ValueError("expected two count tuples")
        if len(self.daily) != 5 or len(self.both) != 10:
            raise ValueError("all five days and ten pairs are required")
        if any(type(n) is not int or not 0 <= n <= self.size for n in self.daily + self.both):
            raise ValueError("invalid headcount")
        for (i, j), n in zip(PAIRS, self.both, strict=True):
            if n > min(self.daily[i], self.daily[j]) or self.daily[i] + self.daily[j] - n > self.size:
                raise ValueError("impossible pair count")

    def swap(self, i: int, j: int) -> Sheet:
        values = list(self.both)
        values[i], values[j] = values[j], values[i]
        return Sheet(self.size, self.daily, tuple(values))


def report(records: Register) -> Sheet:
    if any(type(v) is not int or not 0 <= v < 32 for v in records):
        raise ValueError("invalid register")
    per_day = [{r for r, v in enumerate(records) if v & (1 << i)} for i in range(5)]
    return Sheet(
        len(records), tuple(map(len, per_day)), tuple(len(per_day[i] & per_day[j]) for i, j in PAIRS)
    )


def need(records: Register) -> int:
    return sum(value.bit_count() >= 3 for value in records)
