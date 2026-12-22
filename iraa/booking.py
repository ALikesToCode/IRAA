"""Which outcomes of a missing booking receipt are consistent with all three logs?"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

DESKS = "ABC"
PEOPLE = "PQRST"
OUTCOMES = ("changed", "unchanged")
IMPOSSIBLE = "-"


@dataclass(frozen=True)
class Attempt:
    person: str
    before: str
    after: str
    receipt: str

    def __post_init__(self) -> None:
        if self.person not in tuple(PEOPLE) or self.receipt not in ("0", "1", "?"):
            raise ValueError("invalid person or receipt")
        if self.before == self.after or not {self.before, self.after} <= {"X", "Y", "-"}:
            raise ValueError("invalid request")


@dataclass(frozen=True)
class Record:
    capacity: tuple[int, int]
    start: str
    end: str
    logs: tuple[tuple[Attempt, ...], ...]
    target: tuple[int, int]  # zero-based desk and position

    def __post_init__(self) -> None:
        if len(self.capacity) != 2 or not all(type(n) is int and n > 0 for n in self.capacity):
            raise ValueError("expected positive room capacities")
        for state in (self.start, self.end):
            if len(state) != len(PEOPLE) or set(state) - set("XY-"):
                raise ValueError("invalid roster")
            if any(state.count(room) > cap for room, cap in zip("XY", self.capacity, strict=True)):
                raise ValueError("roster over capacity")
        if len(self.logs) != len(DESKS) or any(not log for log in self.logs):
            raise ValueError("expected three nonempty logs")
        desk, pos = self.target
        if not (0 <= desk < len(DESKS) and 0 <= pos < len(self.logs[desk])):
            raise ValueError("target out of bounds")
        if self.logs[desk][pos].receipt != "?":
            raise ValueError("target must have a missing receipt")

    def facts(self) -> dict:
        desk, pos = self.target
        return {
            "capacity": dict(zip("XY", self.capacity, strict=True)),
            "people": PEOPLE,
            "start": self.start,
            "end": self.end,
            "logs": {
                name: [[r.person, r.before, r.after, r.receipt] for r in rows]
                for name, rows in zip(DESKS, self.logs, strict=True)
            },
            "target": f"{DESKS[desk]}{pos + 1}",
        }


@dataclass(frozen=True)
class Result:
    count: int = 0
    example: str = IMPOSSIBLE


def apply(capacity: tuple[int, int], state: str, row: Attempt) -> str:
    i = PEOPLE.index(row.person)
    if state[i] != row.before:
        return state
    if row.after != "-" and state.count(row.after) >= capacity["XY".index(row.after)]:
        return state
    return state[:i] + row.after + state[i + 1 :]


def solve(record: Record) -> dict[str, Result]:
    """Count admissible orders for each target result without enumerating the full shuffle."""
    lengths = tuple(map(len, record.logs))

    @cache
    def visit(used: tuple[int, ...], state: str, outcome: int) -> tuple[Result, Result]:
        if used == lengths:
            hit = Result(1, "") if state == record.end else Result()
            return (hit, Result()) if outcome == 1 else (Result(), hit)
        found = [Result(), Result()]
        for desk, position in enumerate(used):
            if position == lengths[desk]:
                continue
            row = record.logs[desk][position]
            updated = apply(record.capacity, state, row)
            changed = int(updated != state)
            if row.receipt not in ("?", str(changed)):
                continue
            next_used = used[:desk] + (position + 1,) + used[desk + 1 :]
            flag = changed if record.target == (desk, position) else outcome
            for index, suffix in enumerate(visit(next_used, updated, flag)):
                if suffix.count:
                    prev = found[index]
                    example = prev.example if prev.count else DESKS[desk] + suffix.example
                    found[index] = Result(prev.count + suffix.count, example)
        return found[0], found[1]

    result = visit((0, 0, 0), record.start, -1)
    visit.cache_clear()
    return dict(zip(OUTCOMES, result, strict=True))


def replay(record: Record, order: str) -> str:
    """Replay one submitted order using explicit memberships, independently of the search."""
    if len(order) != sum(map(len, record.logs)):
        return "length"
    used = [0, 0, 0]
    roster = dict(zip(PEOPLE, record.start, strict=True))
    seats = dict(zip("XY", record.capacity, strict=True))
    outcome = ""
    for desk in order:
        if desk not in DESKS:
            return "order"
        d = DESKS.index(desk)
        if used[d] >= len(record.logs[d]):
            return "order"
        row = record.logs[d][used[d]]
        space = row.after == "-" or list(roster.values()).count(row.after) < seats[row.after]
        success = roster[row.person] == row.before and space
        if row.receipt != "?" and success != (row.receipt == "1"):
            return "receipt"
        if (d, used[d]) == record.target:
            outcome = "changed" if success else "unchanged"
        if success:
            roster[row.person] = row.after
        used[d] += 1
    return outcome if "".join(roster.values()) == record.end else "end"
