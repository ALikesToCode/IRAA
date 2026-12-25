"""Sample a changed permission without conditioning on any participant's answer."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, replace
from itertools import combinations
from random import Random

from .sheet import COUNT, TEAMS, Session, Sheet, distance
from .solve import Solution, join, session_costs, solutions


@dataclass(frozen=True)
class Pair:
    smaller: Sheet
    larger: Sheet
    attempt: int


def proposal(rng: Random) -> Sheet:
    def session() -> Session:
        booked = "".join(rng.sample(TEAMS, COUNT))
        sizes = rng.sample([4, 4, 4, 4, 4, 5, 5], COUNT)
        return Session(booked, tuple("".join(sorted(rng.sample(TEAMS, n))) for n in sizes))

    pairs = ["".join(p) for p in combinations(TEAMS, 2)]
    conflicts = tuple(sorted(rng.sample(pairs, 7)))
    fees = tuple(rng.sample([100, 100, 200, 200, 300, 300, 400], COUNT))
    am, pm = session(), session()
    while any(a == b for a, b in zip(am.booked, pm.booked, strict=True)):
        pm = session()
    return Sheet(am, pm, fees, conflicts)


def withdraw(sheet: Sheet, side: int, index: int, team: str) -> Sheet:
    period = sheet.sessions[side]
    cells = list(period.eligible)
    if team not in cells[index]:
        raise ValueError("permission already absent")
    cells[index] = cells[index].replace(team, "")
    revised = Session(period.booked, tuple(cells))
    return replace(sheet, afternoon=revised) if side else replace(sheet, morning=revised)


def choices(sheet: Sheet) -> bool:
    retained = sum(t in cell for p in sheet.sessions for t, cell in zip(p.booked, p.eligible, strict=True))
    if retained < 8:
        return False
    for period in sheet.sessions:
        if min("".join(period.eligible).count(t) for t in TEAMS) < 2:
            return False
    for am, pm in zip(sheet.morning.eligible, sheet.afternoon.eligible, strict=True):
        if sum(sheet.independent(a, b) for a in am for b in pm) < 5:
            return False
    return True


def competitive(result: Solution, costs: tuple[dict[str, int], dict[str, int]]) -> bool:
    if len(result.feasible) < 24 or len(result.best) > 4:
        return False
    afternoon = sorted(costs[1].values())
    cheaper = sum(bisect_left(afternoon, result.minimum - c) for c in costs[0].values())
    if not 250 <= cheaper <= 4000:
        return False
    for i, rows in enumerate(costs):
        floor = min(rows.values())
        fixed = [cost for p, cost in result.feasible.items() if rows[p[i]] == floor]
        if fixed and min(fixed) < result.minimum + 200:
            return False
    return True


def changed(before: Solution, after: Solution) -> bool:
    if after.minimum < before.minimum + 200:
        return False
    return all(
        distance(a, b) >= 8
        and all(sum(x != y for x, y in zip(u, v, strict=True)) >= 3 for u, v in zip(a, b, strict=True))
        for a in before.best
        for b in after.best
    )


def find_pair(sheet: Sheet, rng: Random, attempt: int) -> Pair | None:
    if not choices(sheet):
        return None
    am, pm = (session_costs(period, sheet.fees) for period in sheet.sessions)
    plans = join(sheet, am, pm)
    if len(plans) < 24:
        return None
    before = solutions(plans)
    if not competitive(before, (am, pm)):
        return None
    slots = [(side, i, t) for side, row in enumerate(before.best[0]) for i, t in enumerate(row)]
    rng.shuffle(slots)
    for side, i, team in slots:
        if any(p[side][i] != team for p in before.best):
            continue
        revised = withdraw(sheet, side, i, team)
        if not choices(revised):
            continue
        remaining = {p: cost for p, cost in plans.items() if p[side][i] != team}
        if len(remaining) < 24:
            continue
        after = solutions(remaining)
        if not changed(before, after):
            continue
        rows = [am, pm]
        rows[side] = {r: cost for r, cost in rows[side].items() if r[i] != team}
        if competitive(after, (rows[0], rows[1])):
            return Pair(sheet, revised, attempt)
    return None


def draw(key: int) -> Pair:
    rng = Random(key)
    for attempt in range(1, 1001):
        sheet = proposal(rng)
        if pair := find_pair(sheet, rng, attempt):
            return pair
    raise ValueError("no pair within the fixed budget")
