"""Generate reproducible districts before collecting any participant decisions."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import permutations
from random import Random
from string import ascii_lowercase, ascii_uppercase

from .coverage import District, Optimum, placements, preview, solve
from .world import Job, Outcome

ROUTES = ("cedar", "lime", "birch", "elm", "oak")
SIZES = {"local": (15, 12, 5, 3, 3), "regional": (22, 18, 6, 4, 5)}


def draw(rng: Random, size: str) -> District:
    site_count, groups, reserve, teams, routes = SIZES[size]
    names = ascii_uppercase[:site_count]
    schools = ascii_lowercase[:groups]
    students = tuple(rng.randint(4, 17) for _ in schools)
    fees = tuple(rng.randint(3, 11) for _ in names)
    excluded = rng.sample(names, site_count // 5)
    approvals = []
    for name in names:
        issue = rng.randint(12, 89)
        state = "no" if name in excluded else "yes"
        approvals.append((name, issue, state))
        if rng.random() < 0.55:
            approvals.append((name, issue - 1, "yes" if state == "no" else "no"))
        if rng.random() < 0.4:
            approvals.append((name, issue + 1, "draft"))
    rng.shuffle(approvals)
    catchments = [rng.sample(schools, rng.randint(5, 7)) for _ in names]
    buses = tuple(
        (route, tuple("".join(sorted(rng.sample(pool, rng.randint(2, 5)))) for pool in catchments))
        for route in ROUTES[:routes]
    )
    return District(students, fees, tuple(approvals), buses, reserve, teams, reserve * 7)


EDITS = ("approval", "fee", "stop", "receipt")


def _edits(area: District, change: str, best: Optimum):
    # Try single changes only where they can affect every current winner.
    if change == "receipt":
        yield area
        return
    shared = set.intersection(*(set(group) for group in best.choices))
    for site in sorted(shared):
        i = area.sites.index(site)
        if change == "approval":
            last = max(n for name, n, state in area.approvals if name == site and state != "draft")
            approvals = tuple(
                (name, n, "no" if name == site and n == last else state) for name, n, state in area.approvals
            )
            yield replace(area, approvals=approvals)
        if change == "fee":
            delta = 1 + area.budget - min(area.cost(row) for row in best.choices)
            if area.fees[i] + delta <= 11:
                fees = list(area.fees)
                fees[i] += delta
                yield replace(area, fees=tuple(fees))
        if change == "stop":
            for j, (name, rows) in enumerate(area.buses):
                if len(rows[i]) <= 2:
                    continue
                for group in rows[i]:
                    updated = list(rows)
                    updated[i] = rows[i].replace(group, "")
                    buses = list(area.buses)
                    buses[j] = (name, tuple(updated))
                    yield replace(area, buses=tuple(buses))


def _schedules(area: District, best: Optimum) -> set[tuple[str, str]]:
    # A missed delivery must sometimes require sending different teams.
    result = set(permutations(dict(area.buses), 2))
    for sites in best.choices:
        winning = {}
        for name, _ in area.buses:
            table = placements(area, sites, name)
            top = max(table.values())
            winning[name] = {active for active, value in table.items() if value == top}
        result = {(a, b) for a, b in result if winning[a].isdisjoint(winning[b])}
    return result


def _challenging(area: District, best: Optimum) -> bool:
    if len(best.choices) > 4 or best.feasible < (100 if area.teams == 3 else 2000):
        return False
    return all(len(set(preview(area, row).values())) > 1 for row in best.choices)


def _candidate(area: District, change: str):
    first = solve(area)
    if not _challenging(area, first):
        return
    orders = _schedules(area, first)
    for index, other in enumerate(_edits(area, change, first)):
        if change == "stop" and any(
            min(preview(other, row).values()) >= first.guarantee for row in first.choices
        ):
            continue
        second = first if change == "receipt" else solve(other)
        if not _challenging(other, second):
            continue
        if change != "receipt" and (
            first.guarantee <= second.guarantee
            or any(len(set(a) - set(b)) < 2 for a in first.choices for b in second.choices)
        ):
            continue
        options = sorted(orders & _schedules(other, second))
        if options:
            yield index, other, options


@dataclass(frozen=True)
class Pair:
    seed: int
    change: str
    draw_index: int
    edit_index: int
    jobs: tuple[Job, Job]


@lru_cache(maxsize=64)
def pair(seed: int, change: str) -> Pair:
    rng = Random(f"iraa-workshop-1/{seed}/{change}")
    size = "local" if change == "approval" else "regional"
    outcome: Outcome = {"approval": "recorded", "fee": "reroute", "stop": "withdrawn", "receipt": "recorded"}[
        change
    ]
    for attempt in range(500):
        area = draw(rng, size)
        chosen = next(_candidate(area, change), None)
        if chosen is not None:
            index, other, options = chosen
            before, after = rng.choice(options)
            issue = rng.randint(10, 90)
            second: Outcome = "reroute" if change == "receipt" else outcome
            left = Job(area, issue, before, after, outcome)
            right = Job(other, issue, before, after, second)
            return Pair(seed, change, attempt, index, (left, right))
    raise ValueError(f"no qualifying {change} pair for seed {seed}")
