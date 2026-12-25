"""Enumerate qualifying rosters by session. Join them on all seven independence checks."""

from __future__ import annotations

from dataclasses import dataclass

from .sheet import COUNT, TEAMS, Plan, Session, Sheet


@dataclass(frozen=True)
class Solution:
    feasible: dict[Plan, int]
    minimum: int
    best: tuple[Plan, ...]


def session_costs(period: Session, fees: tuple[int, ...]) -> dict[str, int]:
    rows: dict[str, int] = {}

    def assign(prefix: str, cost: int) -> None:
        i = len(prefix)
        if i == COUNT:
            rows[prefix] = cost
            return
        for team in period.eligible[i]:
            if team not in prefix:
                assign(prefix + team, cost + (0 if team == period.booked[i] else fees[i]))

    assign("", 0)
    return rows


def solutions(plans: dict[Plan, int]) -> Solution:
    if not plans:
        raise ValueError("no independent rota")
    minimum = min(plans.values())
    return Solution(plans, minimum, tuple(p for p, value in plans.items() if value == minimum))


def join(sheet: Sheet, am: dict[str, int], pm: dict[str, int]) -> dict[Plan, int]:
    # Each bit identifies a possible afternoon row. A column retains only
    # the rows which give its morning reviewer an independent partner.
    rows = list(pm)
    masks = [
        {a: sum(1 << j for j, b in enumerate(rows) if sheet.independent(a, b[i])) for a in TEAMS}
        for i in range(COUNT)
    ]
    result = {}
    for morning, price in am.items():
        usable = (1 << len(rows)) - 1
        for i, team in enumerate(morning):
            usable &= masks[i][team]
        while usable:
            bit = usable & -usable
            afternoon = rows[bit.bit_length() - 1]
            result[morning, afternoon] = price + pm[afternoon]
            usable -= bit
    return result


def solve(sheet: Sheet) -> Solution:
    am, pm = (session_costs(period, sheet.fees) for period in sheet.sessions)
    return solutions(join(sheet, am, pm))
