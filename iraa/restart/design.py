"""Choose two solvable cards whose tables differ at just one entry."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random

from .sheet import KEYS, LIMIT, SIZE, Sheet
from .solve import Solutions, edits, solve


@dataclass(frozen=True)
class Pair:
    before: Sheet
    after: Sheet
    attempt: int


def sample(rng: Random) -> Sheet:
    return Sheet(
        tuple(
            tuple(
                offset + (rng.randrange(SIZE) if i else 0 if button == "A" else rng.randrange(1, SIZE))
                for offset in (0, SIZE)
                for i in range(SIZE)
            )
            for button in KEYS
        )
    )


def change(sheet: Sheet, button: int, mode: int, target: int) -> Sheet:
    columns = list(sheet.columns)
    row = columns[button]
    columns[button] = row[:mode] + (target,) + row[mode + 1 :]
    return Sheet(tuple(columns))


def candidates(sheet: Sheet) -> Solutions | None:
    answers = solve(sheet)
    if not answers or answers.length != LIMIT or not answers.orders or answers.width < 450:
        return None
    if not all(set(order) == set(KEYS) for order in answers.orders):
        return None
    return answers


def draw(seed: int) -> Pair:
    rng = Random(seed)
    for attempt in range(1, 20001):
        before = sample(rng)
        left = candidates(before)
        if not left:
            continue
        for _ in range(48):
            button = rng.randrange(len(KEYS))
            mode = rng.randrange(2) * SIZE + rng.randrange(1, SIZE)
            original = before.columns[button][mode]
            target = (original + rng.randrange(1, SIZE)) % SIZE + mode // SIZE * SIZE
            after = change(before, button, mode, target)
            right = candidates(after)
            if right and all(edits(x, y) >= 5 for x in left.orders for y in right.orders):
                return Pair(before, after, attempt)
    raise ValueError("no eligible pair")
