"""Change one register entry while preserving both the fault model and the deadline."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import product
from random import Random

from .desk import Dispatcher, Roster

SIZES = {"depot": (6, 4, 5), "town": (7, 6, 5), "district": (9, 9, 7)}


@dataclass(frozen=True)
class Pair:
    rosters: tuple[Roster, Roster]
    deadline: int
    draw: int


def _draw(rng: Random, size: str) -> Roster | None:
    n, m, count = SIZES[size]
    labels = list("PQRSTUV"[:count])
    offices = labels + labels[: n - count]
    rng.shuffle(offices)
    groups = [sum(1 << j for j, g in enumerate(offices) if g == key) for key in labels]
    records = []
    for i in range(m):
        route = "XYZ"[i % 3]
        for _ in range(100):
            bits = rng.randrange(1 << n)
            if all(
                row != bits and (d == route or sum(bool((bits ^ row) & g) for g in groups) >= 3)
                for row, d in records
            ):
                records.append((bits, route))
                break
        else:
            return None
    rng.shuffle(records)
    times = tuple(rng.randint(1, 6) for _ in range(n))
    rows = tuple((f"{bits:0{n}b}"[::-1], d) for bits, d in records)
    if any(len(set(col)) == 1 for col in zip(*(bits for bits, _ in rows), strict=True)):
        return None
    return Roster(times, "".join(offices), rows)


def _edits(rng: Random, roster: Roster):
    records = roster.records
    cells = list(product(range(len(records)), range(len(roster.minutes))))
    rng.shuffle(cells)
    for i, j in cells:
        bits, route = records[i]
        new = bits[:j] + ("0" if bits[j] == "1" else "1") + bits[j + 1 :]
        others = records[:i] + records[i + 1 :]
        if new in dict(others) or all(row[j] == new[j] for row, _ in others):
            continue
        if any(
            dest != route and len({g for x, y, g in zip(row, new, roster.offices, strict=True) if x != y}) < 3
            for row, dest in others
        ):
            continue
        yield replace(roster, records=records[:i] + ((new, route),) + records[i + 1 :])


def viable(planner: Dispatcher, minutes: int) -> set[str]:
    return set().union(*(op.feasible(minutes) for op in planner.openings().values()))


def _eligible(size: str, a: set[str], b: set[str]) -> bool:
    if not a or not b or a & b:
        return False
    if size == "depot":
        return True
    if {s[0] for s in a} & {s[0] for s in b}:
        return False
    if size == "town":
        return True
    return any(all(s[1] != s[2] for s in choices) for choices in (a, b))


@lru_cache(maxsize=64)
def pair(seed: int, size: str) -> Pair:
    if type(seed) is not int or size not in SIZES:
        raise ValueError("invalid call sheet request")
    rng = Random(f"iraa-calls-1/{seed}/{size}")
    for draw in range(1, 2501):
        roster = _draw(rng, size)
        if roster is None:
            continue
        original = Dispatcher(roster)
        fastest = original.minimum(original.all)
        if sum(op.minimum == fastest for op in original.openings().values()) > 2:
            continue
        for other in _edits(rng, roster):
            revised = Dispatcher(other)
            deadline = max(fastest, revised.minimum(revised.all))
            if _eligible(size, viable(original, deadline), viable(revised, deadline)):
                return Pair((roster, other), deadline, draw)
    raise ValueError("no qualifying pair in 2500 draws")
