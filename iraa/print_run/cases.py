"""Paired orders that change the optimal first register without changing the task."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from random import Random
from string import ascii_lowercase

from .desk import STOP, Planner, Press, Rule

# Number of registers, possible records, batches and minutes.
SIZES = {"school": (6, 10, 8, 12), "district": (9, 20, 11, 15), "region": (12, 36, 14, 18)}
EDITS = ("permission", "cost", "deadline")


@dataclass(frozen=True)
class Pair:
    orders: tuple[Press, Press]
    draw: int


def draw(rng: Random, size: str) -> Press:
    checks, n, b, window = SIZES[size]
    costs = tuple(rng.randint(1, 3) for _ in range(checks))
    batches = ((3, 6), (4, 9)) + tuple((rng.randint(2, 8), rng.randint(8, 31)) for _ in range(b - 2))
    records = tuple(
        (format(i, f"0{checks}b"), "ab" + "".join(k for k in ascii_lowercase[2:b] if rng.randrange(100) < 52))
        for i in rng.sample(range(2**checks), n)
    )
    return Press(window, costs, batches, records)


def _changes(rng: Random, press: Press, edit: str, first: str):
    if edit == "deadline":
        yield replace(press, window=press.window - 1)
    elif edit == "cost":
        prices = list(press.costs)
        prices[press.checks.index(first)] += 1
        yield replace(press, costs=tuple(prices))
    else:
        removals = [(i, k) for i, (_, allowed) in enumerate(press.records) for k in allowed[2:]]
        rng.shuffle(removals)
        for i, k in removals[:10]:
            rows = list(press.records)
            bits, allowed = rows[i]
            rows[i] = bits, allowed.replace(k, "")
            yield replace(press, records=tuple(rows))


def _eligible(planner: Planner) -> bool:
    optimum = planner.optimum()
    return len(optimum.best) == 1 and STOP not in optimum.best and optimum.students > optimum.moves[STOP]


@lru_cache(maxsize=64)
def pair(seed: int, size: str, edit: str) -> Pair:
    if size not in SIZES or edit not in EDITS or type(seed) is not int:
        raise ValueError("invalid print order request")
    rng = Random(f"iraa-print-1/{seed}/{size}/{edit}")
    for trial in range(1, 101):
        press = draw(rng, size)
        original = Planner(press)
        if not _eligible(original):
            continue
        before = original.optimum()
        (first,) = before.best
        for altered in _changes(rng, press, edit, first):
            after = Planner(altered)
            if not _eligible(after):
                continue
            other = after.optimum()
            if first not in other.best and other.students < before.students:
                return Pair((press, altered), trial)
    raise ValueError("no qualifying pair within 100 draws")


def short_sighted(planner: Planner, depth: int) -> Rule:
    """Replan at each observation, assuming at most depth more checks before printing."""
    if depth not in (1, 2):
        raise ValueError("expected one or two checks")

    def preview(rows: int, minutes: int, left: int) -> tuple[int, str]:
        best = planner.stop(rows, minutes)[0], STOP
        if left:
            for key, no, yes, t in planner.splits(rows, minutes):
                total = sum(preview(part, t, left - 1)[0] for part in (no, yes))
                if total > best[0]:
                    best = total, key
        return best

    def choose(rows: int, minutes: int) -> Rule:
        _, move = preview(rows, minutes, depth)
        if move == STOP:
            return planner.stop(rows, minutes)[1]
        yes = planner.yes[move] & rows
        t = minutes - planner.press.costs[planner.press.checks.index(move)]
        return move, choose(rows ^ yes, t), choose(yes, t)

    return choose(planner.all, planner.press.window)
