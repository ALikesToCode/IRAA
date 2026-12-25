"""Check a proposed extreme by two short certificates, independently of the optimizer."""

from __future__ import annotations

from itertools import permutations

from .sheet import DAYS, PAIRS, Register, Sheet

# Positions are the five named days, then the ten pairs in the displayed order.
Weights = tuple[int, ...]
_FEATURES = tuple(DAYS) + tuple(DAYS[i] + DAYS[j] for i, j in PAIRS)


def _column(words: str) -> Weights:
    return tuple(int(all(day in words for day in key)) for key in _FEATURES)


def _patterns() -> tuple[tuple[Weights, int], ...]:
    rows = []
    for mask in range(32):
        words = "".join(day for i, day in enumerate(DAYS) if mask & (1 << i))
        rows.append((_column(words), int(len(words) >= 3)))
    return tuple(rows)


def _certificates() -> tuple[Weights, ...]:
    """All day renamings of four signed counts, validated on single teachers."""
    found = set()
    for a, b, c, d, e in permutations(range(5)):

        def link(i: int, j: int) -> int:
            return 5 + PAIRS.index((min(i, j), max(i, j)))

        ad, bc, bd, cd = link(a, d), link(b, c), link(b, d), link(c, d)
        ae, be, ce, de = (link(i, e) for i in (a, b, c, d))
        for plus, minus in (
            ((e, e, ad, bc), (ae, de)),
            ((e, e, e, ad, bc), (ae, be, ce, de)),
            ((d, e, e, bc), (be, ce, de)),
            ((e, e, bc, bd, cd), (be, ce, de)),
        ):
            found.add(tuple(plus.count(i) - minus.count(i) for i in range(15)))
    patterns = _patterns()
    for weights in found:
        if any(dot(weights, row) < cost for row, cost in patterns):
            raise ArithmeticError("invalid upper bound")
    return tuple(sorted(found))


def dot(weights: Weights, counts: Weights) -> int:
    return sum(w * x for w, x in zip(weights, counts, strict=True))


CERTIFICATES = _certificates()


def upper(sheet: Sheet) -> tuple[int, Weights]:
    features = sheet.daily + sheet.both
    return min((dot(w, features), w) for w in CERTIFICATES)


def tight_forms(sheet: Sheet, maximum: int) -> set[Weights]:
    """In this four-form library the sorted coefficients identify each form."""
    return {tuple(sorted(w)) for w in CERTIFICATES if dot(w, sheet.daily + sheet.both) == maximum}


def check(sheet: Sheet, maximum: int, example: Register, weights: Weights) -> None:
    """Prove both directions without trusting a particular bound family or search."""
    if len(example) != sheet.size or any(type(x) is not int or x not in range(32) for x in example):
        raise ValueError("invalid witness")
    if type(maximum) is not int or len(weights) != 15 or any(type(w) is not int for w in weights):
        raise ValueError("invalid proof")
    patterns = _patterns()
    if any(dot(weights, row) < cost for row, cost in patterns):
        raise ValueError("unsafe bound")
    totals = tuple(sum(patterns[x][0][i] for x in example) for i in range(15))
    if totals != sheet.daily + sheet.both or sum(patterns[x][1] for x in example) != maximum:
        raise ValueError("wrong witness")
    if dot(weights, totals) != maximum:
        raise ValueError("loose bound")
