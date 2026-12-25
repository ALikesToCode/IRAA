"""Enumerate the first three days. Join each compatible pair of remaining day counts exactly."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import product

from .sheet import Register, Sheet, need, report


@dataclass(frozen=True)
class Bounds:
    minimum: int
    maximum: int
    example: Register
    groups: int


def _first(sheet: Sheet) -> Iterator[Register]:
    a, b, c, *_ = sheet.daily
    ab, ac, _, _, bc, *_ = sheet.both
    for t in range(1 + min(ab, ac, bc)):
        cells = (
            sheet.size - a - b - c + ab + ac + bc - t,
            a - ab - ac + t,
            b - ab - bc + t,
            ab - t,
            c - ac - bc + t,
            ac - t,
            bc - t,
            t,
        )
        if min(cells) >= 0:
            yield cells


def _split(cells: Register, total: int, a: int, b: int, c: int) -> Iterator[Register]:
    """Choose counts in the four multi-day cells. The four marginal sums force the rest."""
    for t, ab, ac, bc in product(*(range(cells[i] + 1) for i in (7, 3, 5, 6))):
        u, v, w = a - t - ab - ac, b - t - ab - bc, c - t - ac - bc
        if not (0 <= u <= cells[1] and 0 <= v <= cells[2] and 0 <= w <= cells[4]):
            continue
        none = total - u - v - w - ab - ac - bc - t
        if 0 <= none <= cells[0]:
            yield (none, u, v, ab, w, ac, bc, t)


# Joining D and E raises demand by one in a single-absence cell and lowers it
# by one in a double-absence cell. It has no effect in the other two cells.
_GAIN = (1, 2, 4, 0, 7, 3, 5, 6)


def _join(
    cells: Register, d: Register, e: Register, required: int, order: tuple[int, ...]
) -> Register | None:
    together = [max(0, x + y - n) for n, x, y in zip(cells, d, e, strict=True)]
    left = required - sum(together)
    if left < 0:
        return None
    for i in order:
        extra = min(left, min(d[i], e[i]) - together[i])
        together[i] += extra
        left -= extra
    if left:
        return None
    rows = []
    for i, both in enumerate(together):
        rows.extend([i + 24] * both)
        rows.extend([i + 8] * (d[i] - both))
        rows.extend([i + 16] * (e[i] - both))
        rows.extend([i] * (cells[i] - d[i] - e[i] + both))
    return tuple(rows)


@lru_cache(maxsize=512)
def solve(sheet: Sheet) -> Bounds:
    _, _, ad, ae, _, bd, be, cd, ce, de = sheet.both
    minimum, maximum, groups = sheet.size, -1, 0
    example: Register = ()
    for cells in _first(sheet):
        ds = _split(cells, sheet.daily[3], ad, bd, cd)
        es = _split(cells, sheet.daily[4], ae, be, ce)
        for d, e in product(ds, es):
            high = _join(cells, d, e, de, _GAIN)
            if high is None:
                continue
            low = _join(cells, d, e, de, _GAIN[::-1])
            if low is None:
                raise ArithmeticError("inconsistent join")
            groups += 1
            minimum = min(minimum, need(low))
            count = need(high)
            if count > maximum:
                maximum, example = count, high
    if not groups:
        raise ValueError("no compatible register")
    if report(example) != sheet:
        raise ArithmeticError("register does not reproduce the sheet")
    return Bounds(minimum, maximum, example, groups)
