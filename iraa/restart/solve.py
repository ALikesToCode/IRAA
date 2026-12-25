"""Build safe suffixes by tracking what they can recover with and without a missed press."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from .sheet import ALL, HOME, KEYS, LIMIT, SIZE, Sheet

Cover = tuple[int, int]
Rule = Callable[[int], int]
MAX_ORDERS = 8


@dataclass(frozen=True)
class Solutions:
    length: int
    count: int
    orders: tuple[str, ...]
    width: int


def inverse(column: tuple[int, ...]) -> Rule:
    buckets = [0] * len(column)
    for i, target in enumerate(column):
        buckets[target] |= 1 << i

    @cache
    def before(modes: int) -> int:
        result = 0
        while modes:
            bit = modes & -modes
            result |= buckets[bit.bit_length() - 1]
            modes -= bit
        return result

    return before


def extend(cover: Cover, before: Rule) -> Cover | None:
    clean, robust = cover
    # The first press lands and the rest must tolerate a miss, or this press
    # is lost and every remaining press lands.
    safe = before(robust) & clean
    if not safe >> SIZE or not safe & ((1 << SIZE) - 1):
        return None
    return before(clean), safe


def recover(layers: list[dict[Cover, int]], rules: tuple[Rule, ...]) -> tuple[str, ...]:
    paths = {(ALL, ALL): [""]}
    for layer in reversed(layers):
        previous: dict[Cover, list[str]] = {}
        for cover in layer:
            for button, rule in zip(KEYS, rules, strict=True):
                after = extend(cover, rule)
                if after and after in paths:
                    previous.setdefault(cover, []).extend(prefix + button for prefix in paths[after])
        paths = previous
    return tuple(sorted(paths[(HOME, HOME)]))


def solve(sheet: Sheet) -> Solutions | None:
    rules = tuple(map(inverse, sheet.columns))
    layers = [{(HOME, HOME): 1}]
    for length in range(1, LIMIT + 1):
        new: dict[Cover, int] = {}
        for state, count in layers[-1].items():
            for rule in rules:
                key = extend(state, rule)
                if key:
                    new[key] = new.get(key, 0) + count
        if not new:
            return None
        if count := new.get((ALL, ALL)):
            orders = recover(layers, rules) if count <= MAX_ORDERS else ()
            return Solutions(length, count, orders, max(map(len, layers)))
        layers.append(new)
    return None


def edits(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[-1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
    return row[-1]
