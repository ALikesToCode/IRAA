"""How many students can reach a workshop after the bus timetable is known?"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from string import ascii_lowercase, ascii_uppercase


def _positive(value: int) -> bool:
    return type(value) is int and value > 0


@dataclass(frozen=True)
class District:
    students: tuple[int, ...]
    fees: tuple[int, ...]
    approvals: tuple[tuple[str, int, str], ...]
    buses: tuple[tuple[str, tuple[str, ...]], ...]
    reserve: int
    teams: int
    budget: int

    def __post_init__(self) -> None:
        if not 1 <= len(self.students) <= 26 or not 1 <= len(self.fees) <= 26:
            raise ValueError("use up to 26 schools and sites")
        if not all(map(_positive, (*self.students, *self.fees, self.budget, self.teams, self.reserve))):
            raise ValueError("counts and costs must be positive integers")
        if not self.teams <= self.reserve <= len(self.fees):
            raise ValueError("too many teams or reserved sites")
        seen = set()
        for site, issue, state in self.approvals:
            if len(site) != 1 or site not in self.sites or not _positive(issue):
                raise ValueError("unknown site or issue")
            if state not in ("yes", "no", "draft") or (site, issue) in seen:
                raise ValueError("unknown or ambiguous approval")
            seen.add((site, issue))
        if not self.buses or len(dict(self.buses)) != len(self.buses):
            raise ValueError("expected distinct timetables")
        for name, stops in self.buses:
            if not name.isalpha() or len(stops) != len(self.fees):
                raise ValueError("incomplete timetable")
            if any(set(row) - set(self.schools) or len(set(row)) != len(row) for row in stops):
                raise ValueError("unknown or repeated school")

    @property
    def schools(self) -> str:
        return ascii_lowercase[: len(self.students)]

    @property
    def sites(self) -> str:
        return ascii_uppercase[: len(self.fees)]

    @property
    def allowed(self) -> str:
        current = {}
        for site, _, state in sorted(self.approvals):
            if state != "draft":
                current[site] = state
        return "".join(site for site in self.sites if current.get(site) == "yes")

    def sheets(self) -> dict:
        return {
            "schools": dict(zip(self.schools, self.students, strict=True)),
            "offers": dict(zip(self.sites, self.fees, strict=True)),
            "approvals": [list(row) for row in self.approvals],
            "buses": {route: dict(zip(self.sites, stops, strict=True)) for route, stops in self.buses},
        }

    def cost(self, sites: str) -> int:
        return sum(self.fees[self.sites.index(s)] for s in sites)

    def legal(self, sites: str) -> bool:
        return selection(sites, self.reserve, self.allowed) and self.cost(sites) <= self.budget

    def attendance(self, route: str, active: str) -> int:
        stops = dict(self.buses)[route]
        groups = set().union(*(stops[self.sites.index(s)] for s in active))
        return sum(self.students[self.schools.index(s)] for s in groups)


def selection(chosen: str, count: int, pool: str) -> bool:
    return len(chosen) == count == len(set(chosen)) and set(chosen) <= set(pool)


def placements(area: District, held: str, route: str) -> dict[str, int]:
    choices = ("".join(c) for c in combinations(held, area.teams))
    return {active: area.attendance(route, active) for active in choices}


def preview(area: District, held: str) -> dict[str, int]:
    if not area.legal(held):
        raise ValueError("invalid reservation")
    return {route: max(placements(area, held, route).values()) for route, _ in area.buses}


@dataclass(frozen=True)
class Optimum:
    guarantee: int
    choices: tuple[str, ...]
    feasible: int
    runner_up: int | None


def solve(area: District) -> Optimum:
    """Score every affordable reservation, reusing each active team's coverage."""
    pool = area.allowed
    table = {
        active: tuple(area.attendance(route, "".join(active)) for route, _ in area.buses)
        for active in combinations(pool, area.teams)
    }
    best = -1
    second = None
    winners = []
    feasible = 0
    for sites in combinations(pool, area.reserve):
        held = "".join(sites)
        if area.cost(held) > area.budget:
            continue
        feasible += 1
        rows = (table[a] for a in combinations(sites, area.teams))
        score = min(map(max, zip(*rows, strict=True)))
        if score > best:
            second = best if best >= 0 else None
            best, winners = score, [held]
        elif score == best:
            winners.append(held)
        elif second is None or score > second:
            second = score
    if not winners:
        raise ValueError("no affordable reservation")
    return Optimum(best, tuple(winners), feasible, second)
