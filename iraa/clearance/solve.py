"""One bit per order, from AAAAAAAAAA to CCCCCCCCCC in alphabetical order."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from .sheet import BUDGET, OPTIONS, PAIRS, Checks, N, Sheet, differs, price

SPACE = 3**N
ALL = (1 << SPACE) - 1


def _column(i: int, k: int) -> int:
    width = 3 ** (N - i - 1)
    unit = ((1 << width) - 1) << (k * width)
    return unit * (ALL // ((1 << (3 * width)) - 1))


COLUMNS = tuple(tuple(_column(i, k) for k in range(3)) for i in range(N))


@cache
def affordable() -> int:
    buckets = [ALL]
    for column in COLUMNS:
        updated = [0] * (len(buckets) + 2)
        for fee, previous in enumerate(buckets):
            for k, mask in enumerate(column):
                updated[fee + k] |= previous & mask
        buckets = updated
    return sum(buckets[: (BUDGET - 10 * N) // 5 + 1])


def orders(mask: int) -> tuple[str, ...]:
    if mask < 0 or mask > ALL:
        raise ValueError("outside the order book")
    result = []
    while mask:
        bit = mask & -mask
        mask ^= bit
        index = bit.bit_length() - 1
        chars = []
        for _ in range(N):
            index, k = divmod(index, 3)
            chars.append(OPTIONS[k])
        result.append("".join(reversed(chars)))
    return tuple(result)


def _protected(hits: list[int]) -> int:
    # Losing two reports leaves at least three differences if there are
    # five in total, or if four different offices each have a difference.
    total = [ALL, 0, 0, 0, 0, 0]
    offices = [ALL, 0, 0, 0, 0]
    for i, hit in enumerate(hits):
        for j in range(5, 0, -1):
            total[j] |= hit & total[j - 1]
        if i % 2:
            either = hit | hits[i - 1]
            for j in range(4, 0, -1):
                offices[j] |= either & offices[j - 1]
    return total[5] | offices[4]


def covers(checks: Checks) -> dict[tuple[int, int], int]:
    return {
        (u, v): _protected(
            [
                sum(mask for bits, mask in zip(row, column, strict=True) if differs(bits, u, v))
                for row, column in zip(checks, COLUMNS, strict=True)
            ]
        )
        for u, v in PAIRS
    }


def safe_mask(sheet: Sheet, masks: dict[tuple[int, int], int]) -> int:
    safe = ALL
    for pair in sheet.conflicts():
        safe &= masks[pair]
    return safe


@dataclass(frozen=True)
class Solution:
    feasible: dict[str, int]

    @property
    def passing(self) -> tuple[str, ...]:
        return tuple(p for p, fee in self.feasible.items() if fee <= BUDGET)


def solve(sheet: Sheet) -> Solution:
    safe = safe_mask(sheet, covers(sheet.checks))
    return Solution({p: price(p) for p in orders(safe)})
