"""Select pairs of support tables whose optimal opening checks differ after a single edit."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations
from random import Random

from .triage import OFFICES, PANELS, Desk, Solution, solve

SEEDS = (10211, 10247)
SIZES = (9, 16)
EDITS = ("reading", "office", "opening")


@dataclass(frozen=True)
class Table:
    desk: Desk
    solution: Solution


def _draw(rng: Random, size: int) -> Desk:
    count = 6 if size == 9 else 9
    bits = [f"{value:0{count}b}" for value in rng.sample(range(2**count), size)]
    offices = list(OFFICES * (size // 3)) + rng.choices(OFFICES, k=size % 3)
    rng.shuffle(offices)
    panels = list(PANELS * (count // 3))
    rng.shuffle(panels)
    return Desk(
        tuple(rng.randint(1, 4) for _ in PANELS),
        "".join(panels),
        tuple(rng.randint(1, 4) for _ in range(count)),
        tuple(zip(bits, offices, strict=True)),
    )


def _change(rng: Random, desk: Desk, edit: str) -> Desk | None:
    if edit == "opening":
        times = list(desk.opening)
        i = rng.randrange(len(times))
        times[i] += 1 if times[i] < 4 else -1
        return replace(desk, opening=tuple(times))
    rows = list(desk.tickets)
    i = rng.randrange(len(rows))
    bits, office = rows[i]
    if edit == "office":
        office = rng.choice(OFFICES.replace(office, ""))
    else:
        j = rng.randrange(len(bits))
        bits = bits[:j] + str(1 - int(bits[j])) + bits[j + 1 :]
        if bits in dict(rows):
            return None
    rows[i] = (bits, office)
    return replace(desk, tickets=tuple(rows))


def fixed_cost(desk: Desk) -> int:
    """Minutes for a cheapest common checklist that separates tickets bound for different offices."""
    diff = [
        {i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y}
        for (a, office), (b, other) in combinations(desk.tickets, 2)
        if office != other
    ]

    def cost(cols: tuple[int, ...]) -> int:
        opened = {desk.panels[i] for i in cols}
        return sum(desk.minutes[i] for i in cols) + sum(desk.opening[PANELS.index(p)] for p in opened)

    return min(
        cost(cols)
        for n in range(len(desk.minutes) + 1)
        for cols in combinations(range(len(desk.minutes)), n)
        if all(not choices.isdisjoint(cols) for choices in diff)
    )


def _suitable(table: Table) -> bool:
    desk, sol = table.desk, table.solution
    minimum = 5 if len(desk.tickets) == 9 else 8
    return (
        len(sol.trees) <= 16
        and all(len(t) >= 2 * minimum - 1 for t in sol.trees)
        and sol.worst < fixed_cost(desk)
    )


@lru_cache(maxsize=32)
def contrast(seed: int, size: int, edit: str) -> tuple[int, Table, Table]:
    if size not in SIZES or edit not in EDITS:
        raise ValueError("unknown ticket size or edit")
    rng = Random(f"support:{seed}:{size}:{edit}")
    for attempt in range(1, 2001):
        first = _draw(rng, size)
        second = _change(rng, first, edit)
        if second is None:
            continue
        a, b = Table(first, solve(first)), Table(second, solve(second))
        if a.solution.roots.isdisjoint(b.solution.roots) and _suitable(a) and _suitable(b):
            return attempt, a, b
    raise ValueError("no qualifying support pair")
