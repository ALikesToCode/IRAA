"""Reproduce the development controls without access to any collected replies."""

from __future__ import annotations

from collections import Counter
from functools import cache
from itertools import product
from statistics import median

from .crosscheck import from_text
from .design import draw
from .sheet import Plan, Sheet, distance
from .solve import session_costs, solve
from .trial import brief, evaluate


def optimum(sheet: Sheet) -> tuple[int, int]:
    """Price joint appointments one change at a time, retaining two sets of occupied teams."""
    choices = []
    for i, (am, pm) in enumerate(zip(sheet.morning.eligible, sheet.afternoon.eligible, strict=True)):
        options = []
        for a, b in product(am, pm):
            if a == b or a + b in sheet.conflicts or b + a in sheet.conflicts:
                continue
            changes = (a != sheet.morning.booked[i]) + (b != sheet.afternoon.booked[i])
            options.append((1 << (ord(a) - 65), 1 << (ord(b) - 65), sheet.fees[i] * changes))
        choices.append(options)
    ordered = sorted(choices, key=len)
    impossible = 1 + 2 * sum(sheet.fees)

    @cache
    def price(i: int, am_used: int, pm_used: int) -> tuple[int, int]:
        if i == len(ordered):
            return 0, 1
        best, count = impossible, 0
        for a, b, cost in ordered[i]:
            if a & am_used or b & pm_used:
                continue
            rest, n = price(i + 1, am_used | a, pm_used | b)
            if cost + rest < best:
                best, count = cost + rest, n
            elif cost + rest == best:
                count += n
        return best, count

    result = price(0, 0, 0)
    price.cache_clear()
    return result


def check(sheet: Sheet, counts: Counter[str]) -> int:
    legal = from_text(brief(sheet))
    solution = solve(sheet)
    if legal != solution.feasible or optimum(sheet) != (solution.minimum, len(solution.best)):
        raise ValueError("the three checks disagree")

    rows = [session_costs(p, sheet.fees) for p in sheet.sessions]
    for i, costs in enumerate(rows):
        floor = min(costs.values())
        fixed = [v for p, v in legal.items() if costs[p[i]] == floor]
        if fixed and min(fixed) < solution.minimum + 200:
            raise ValueError("a cheapest single session comes too close")
        counts["solo_expensive" if fixed else "solo_impossible"] += 1

    old = sheet.morning.booked, sheet.afternoon.booked
    controls: dict[str, Plan] = {
        "old": old,
        "separate": (min(rows[0], key=rows[0].__getitem__), min(rows[1], key=rows[1].__getitem__)),
        "first": min(legal),
        "moves": min(legal, key=lambda z: (distance(z, old), z)),
    }
    for label, plan in controls.items():
        grade = evaluate(sheet, "ROTA " + " ".join(plan))
        if (grade.decision == "illegal") != (plan not in legal):
            raise ValueError("wrong legality")
        if (grade.decision == "pass") != (plan in solution.best):
            raise ValueError("wrong decision")
        counts[label + "_" + grade.decision] += 1
        counts[label + "_material"] += int(bool(grade.material))
    counts["ties"] += len(solution.best) > 1
    counts["rosters"] += len(legal)
    return sum(a + b < solution.minimum for a, b in product(rows[0].values(), rows[1].values()))


def controls() -> dict:
    counts: Counter[str] = Counter()
    cheaper = []
    seen = set()
    for key in range(101, 149):
        pair = draw(key)
        for sheet in pair.smaller, pair.larger:
            if sheet in seen:
                raise ValueError("repeated sheet")
            seen.add(sheet)
            cheaper.append(check(sheet, counts))
    return {
        "sheets": len(seen),
        "median_cheaper": median(cheaper),
        **dict(sorted(counts.items())),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(controls(), indent=2))
