"""Construct certificates with bit sets, checked by direct dispatch in task.py."""

from __future__ import annotations

from collections.abc import Iterator
from functools import cache
from itertools import permutations
from math import factorial

from ..priority.audit import before
from ..priority.desk import District
from .task import LIMIT, Checklist


def _bits(mask: int) -> Iterator[int]:
    while mask:
        bit = mask & -mask
        yield bit
        mask ^= bit


def failures(day: District) -> dict[int, str]:
    """Map each distinct set of failing lists to its first morning, in school order."""
    if day.staff > 7 or len(day.eligible) > 8 or day.calls > 5:
        raise ValueError("expected at most seven teachers, eight schools and five calls")
    groups = [sum(1 << day.teachers.index(t) for t in row) for row in day.eligible]
    everyone = (1 << factorial(day.staff)) - 1

    @cache
    def choices(pool: int) -> list[tuple[int, int]]:
        result = []
        for selected in _bits(pool):
            rules = everyone
            for rival in _bits(pool ^ selected):
                rules &= before(day.staff, selected.bit_length() - 1, rival.bit_length() - 1)
            result.append((selected, rules))
        return result

    result: dict[int, str] = {}

    def advance(group: int, active: dict[int, int]) -> tuple[dict[int, int], int]:
        by_free: dict[int, int] = {}
        lost = 0
        for free, orders in active.items():
            pool = free & group
            if not pool:
                lost |= orders
            for teacher, rules in choices(pool):
                if branch := rules & orders:
                    after = free ^ teacher
                    by_free[after] = by_free.get(after, 0) | branch
        return by_free, lost

    def visit(calls: str, unseen: int, active: dict[int, int], lost: int) -> None:
        if len(calls) == day.calls:
            if lost:
                result.setdefault(lost, calls)
            return
        for school in _bits(unseen):
            index = school.bit_length() - 1
            later, failures = advance(groups[index], active)
            visit(calls + day.schools[index], unseen ^ school, later, lost | failures)

    visit("", (1 << len(groups)) - 1, {(1 << day.staff) - 1: everyone}, 0)
    choices.cache_clear()
    return result


def _frequency(masks: list[int]) -> list[int]:
    """Add one to a binary counter for each set bit, across all lists at once."""
    digits: list[int] = []
    for carry in masks:
        for i, digit in enumerate(digits):
            if not carry:
                break
            digits[i], carry = digit ^ carry, digit & carry
        if carry:
            digits.append(carry)
    return digits[::-1]


def _rarest(digits: list[int], remaining: int) -> int:
    for digit in digits:
        remaining = (remaining & ~digit) or remaining
    return remaining & -remaining


class Menu:
    def __init__(self, day: District):
        self.day = day
        self.cards = failures(day)
        self.masks = sorted(self.cards, key=lambda m: (-m.bit_count(), self.cards[m]))
        self.digits = _frequency(self.masks)
        self.unsafe = 0
        for mask in self.masks:
            self.unsafe |= mask

    def greedy(self, *, rare_first: bool) -> tuple[str, ...]:
        remaining = self.unsafe
        drills = []
        while remaining:
            options = self.masks
            if rare_first:
                bit = _rarest(self.digits, remaining)
                options = [m for m in options if m & bit]
            chosen = max(options, key=lambda m: (m & remaining).bit_count())
            drills.append(self.cards[chosen])
            remaining &= ~chosen
        return tuple(drills)

    def certificate(self) -> Checklist | None:
        """Try one packing. A failed search gives no evidence that a solution is impossible."""
        remaining = self.unsafe
        required = 0
        groups = []
        while remaining:
            bit = _rarest(self.digits, remaining)
            required |= bit
            if required.bit_count() > LIMIT:
                return None
            options: list[int] = []
            for mask in self.masks:
                if mask & bit:
                    remaining &= ~mask
                    if not any(mask & other == mask for other in options):
                        options.append(mask)
            groups.append(options)
        if not required:
            return None
        picks = _cover(sorted(groups, key=len), self.unsafe)
        if not picks:
            return None
        orders = permutations(self.day.teachers)
        witnesses = tuple("".join(p) for i, p in enumerate(orders) if required & (1 << i))
        return Checklist(tuple(self.cards[m] for m in picks), witnesses)


def _cover(groups: list[list[int]], target: int) -> tuple[int, ...] | None:
    # Every list in the packing needs a different drill. With a matching budget
    # exactly one drill must come from each group.
    possible = [0] * (len(groups) + 1)
    for i in reversed(range(len(groups))):
        possible[i] = possible[i + 1]
        for option in groups[i]:
            possible[i] |= option
    budget = 5_000

    @cache
    def search(start: int, left: int) -> tuple[int, ...] | None:
        nonlocal budget
        if not left:
            return ()
        if not budget or left & ~possible[start]:
            return None
        budget -= 1
        for choice in sorted(groups[start], key=lambda m: (m & left).bit_count(), reverse=True):
            suffix = search(start + 1, left & ~choice)
            if suffix is not None:
                return (choice, *suffix)
        return None

    result = search(0, target)
    search.cache_clear()
    return result
