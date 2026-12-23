"""Bus dispatch when several registers can share one stale source."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from string import ascii_uppercase


@dataclass(frozen=True)
class Roster:
    minutes: tuple[int, ...]
    offices: str
    records: tuple[tuple[str, str], ...]

    def __post_init__(self):
        if not 3 <= len(self.minutes) <= 10 or not 2 <= len(self.records) <= 24:
            raise ValueError("unexpected number of checks or records")
        if len(self.offices) != len(self.minutes) or set(self.offices) - set(ascii_uppercase):
            raise ValueError("each check needs one office letter")
        if any(type(cost) is not int or cost <= 0 for cost in self.minutes):
            raise ValueError("expected positive whole minutes")
        if len(dict(self.records)) != len(self.records) or len({d for _, d in self.records}) < 2:
            raise ValueError("expected distinct records with at least two destinations")
        for row, route in self.records:
            if len(row) != len(self.minutes) or set(row) - set("01") or route not in ("X", "Y", "Z"):
                raise ValueError("invalid bus record")

    @property
    def names(self) -> str:
        return ascii_uppercase[: len(self.minutes)]

    def facts(self) -> dict:
        return {
            "checks": {
                k: {"minutes": t, "office": g}
                for k, t, g in zip(self.names, self.minutes, self.offices, strict=True)
            },
            "records": [list(row) for row in self.records],
        }

    def reports(self) -> dict[int, str]:
        """Enumerate every transcript. The same office can give any subset of wrong answers."""
        outcomes = {}
        for office in sorted(set(self.offices)):
            mask = sum(1 << j for j, g in enumerate(self.offices) if g == office)
            flips = mask
            while True:
                for bits, route in self.records:
                    reported = int(bits[::-1], 2) ^ flips
                    if outcomes.setdefault(reported, route) != route:
                        raise ValueError("even all checks can leave the route ambiguous")
                if flips == 0:
                    break
                flips = (flips - 1) & mask
        return outcomes

    def validate(self, calls: str):
        if type(calls) is not str or len(calls) != 3 or set(calls) - set(self.names) or calls[0] in calls[1:]:
            raise ValueError("expected the first call and a different follow-up for each reply")


@dataclass(frozen=True)
class Opening:
    first: str
    minimum: int
    zero: dict[str, int]
    one: dict[str, int]

    def feasible(self, deadline: int) -> set[str]:
        return {
            self.first + z + o
            for z, t in self.zero.items()
            if t <= deadline
            for o, u in self.one.items()
            if u <= deadline
        }


class Dispatcher:
    """Minimize the longest call sequence until one destination remains possible."""

    def __init__(self, roster: Roster):
        self.roster = roster
        self.cost = dict(zip(roster.names, roster.minutes, strict=True))
        self.reports = roster.reports()
        self.all = (1 << len(self.reports)) - 1
        self.yes = {
            name: sum(1 << i for i, bits in enumerate(self.reports) if bits & (1 << j))
            for j, name in enumerate(roster.names)
        }
        routes = tuple(
            sum(1 << i for i, d in enumerate(self.reports.values()) if d == route) for route in "XYZ"
        )
        # A previous call is constant on this set, so it cannot split any future state.
        columns = tuple(zip(roster.minutes, self.yes.values(), strict=True))
        limit = sum(roster.minutes) + 1

        @cache
        def minimum(rows: int) -> int:
            if rows & routes[0] == rows or rows & routes[1] == rows or rows & routes[2] == rows:
                return 0
            best = limit
            for cost, column in columns:
                yes = rows & column
                if yes and yes != rows:
                    later = minimum(yes)
                    if cost + later < best:
                        best = min(best, cost + max(later, minimum(rows ^ yes)))
            return best

        self.minimum = minimum

    def parts(self, rows: int, key: str) -> tuple[int, int]:
        yes = rows & self.yes[key]
        return rows ^ yes, yes

    def after(self, rows: int, name: str) -> int:
        """Even a redundant prescribed call spends minutes on the clock."""
        no, yes = self.parts(rows, name)
        return self.cost[name] + max(self.minimum(no), self.minimum(yes))

    def openings(self) -> dict[str, Opening]:
        def branch(first: str, rows: int) -> dict[str, int]:
            return {key: self.cost[first] + self.after(rows, key) for key in self.cost if key != first}

        result = {}
        for key in self.cost:
            no, yes = self.parts(self.all, key)
            result[key] = Opening(key, self.after(self.all, key), branch(key, no), branch(key, yes))
        return result

    def required(self, calls: str) -> int:
        self.roster.validate(calls)
        first, zero, one = calls
        no, yes = self.parts(self.all, first)
        return self.cost[first] + max(self.after(no, zero), self.after(yes, one))

    def trace(self, calls: str) -> dict:
        """Follow a longest feasible history after the two commitments and optimal play."""
        self.roster.validate(calls)
        rows = self.all
        steps = []
        key = calls[0]
        while True:
            left, right = self.parts(rows, key)
            if not steps:
                times = [self.after(left, calls[1]), self.after(right, calls[2])]
            else:
                times = [self.minimum(left), self.minimum(right)]
            answer = int(times[1] > times[0] or not left)
            before = rows
            rows = (left, right)[answer]
            steps.append(
                {"call": key, "reply": answer, "minutes": self.cost[key], "remaining": times[answer]}
            )
            if len(steps) == 1:
                key = calls[1 + answer]
            elif not times[answer]:
                break
            else:
                key = next(k for k in self.cost if self.after(rows, k) == times[answer])
        return {"steps": steps, "before_last": self._witnesses(before), "final": self._witnesses(rows)}

    def _witnesses(self, rows: int) -> dict:
        result = {}
        for i, (bits, route) in enumerate(self.reports.items()):
            if not rows & (1 << i) or route in result:
                continue
            for index, (actual, dest) in enumerate(self.roster.records, 1):
                if dest != route:
                    continue
                flips = int(actual[::-1], 2) ^ bits
                offices = {g for j, g in enumerate(self.roster.offices) if flips & (1 << j)}
                if len(offices) <= 1:
                    result[route] = {"record": index, "possible_stale": next(iter(offices), None)}
                    break
        return result
