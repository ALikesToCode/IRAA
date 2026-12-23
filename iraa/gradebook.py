"""Find shortest grade imports that distinguish all seven final reports."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
from typing import NamedTuple

LEARNERS = "XYZ"
BUILDS = ("correct", "zero", "arrival", "forget", "best", "shared", "equal")
PAIRS = tuple(combinations(range(len(BUILDS)), 2))
ALL = (1 << len(PAIRS)) - 1
DETECT = sum(1 << i for i, (a, _) in enumerate(PAIRS) if a == 0)


class Event(NamedTuple):
    key: str
    learner: str
    attempt: int
    revision: int
    mark: str


type Log = tuple[Event, ...]


def _mark(events: Log, build: str) -> str:
    """Replay a single learner's events on a fresh build."""
    records: dict[int, Event] = {}
    high = 0
    for event in events:
        if build == "zero" and event.mark == "0":
            continue
        old = records.get(event.attempt)
        prior = old.revision if old else 0
        if build == "shared":
            prior = high
        accepted = event.revision > prior or (build == "equal" and event.revision == prior)
        if build != "arrival" and not accepted:
            continue
        high = event.revision
        if build == "forget" and event.mark == "-":
            records.pop(event.attempt, None)
        else:
            records[event.attempt] = event
    active = {a: row.mark for a, row in records.items() if row.mark != "-"}
    if build == "best":
        return max(active.values(), default="-")
    return active[max(active)] if active else "-"


def replay(log: Log) -> tuple[str, ...]:
    groups = [tuple(e for e in log if e.learner == learner) for learner in LEARNERS]
    return tuple("".join(_mark(group, build) for group in groups) for build in BUILDS)


def select(log: Log, keys: str) -> Log:
    return tuple(row for row in log if row.key in keys)


def differences(reports: tuple[str, ...]) -> int:
    return sum(1 << bit for bit, (a, b) in enumerate(PAIRS) if reports[a] != reports[b])


def _options(group: Log) -> dict[int, list[str]]:
    # Events of one learner never affect another. A longer local test with the
    # same distinctions cannot be part of any shortest whole-class test.
    result: dict[int, list[str]] = {}
    for size in range(len(group) + 1):
        for rows in combinations(group, size):
            mask = differences(tuple(_mark(rows, build) for build in BUILDS))
            paths = result.setdefault(mask, [])
            if not paths or len(paths[0]) == size:
                paths.append("".join(e.key for e in rows))
    return result


@dataclass(frozen=True)
class Solution:
    shortest: tuple[str, ...]
    detect: int | None


def solve(log: Log) -> Solution:
    keys = "".join(row.key for row in log)
    if keys != "".join(sorted(set(keys))) or any(len(row.key) != 1 for row in log):
        raise ValueError("expected unique, ordered single-letter keys")
    if any(e.learner not in tuple(LEARNERS) for e in log):
        raise ValueError("unknown learner")
    groups = [_options(tuple(e for e in log if e.learner == learner)) for learner in LEARNERS]
    optimum = detect = len(log) + 1
    tests: list[str] = []
    # One different character suffices to distinguish two complete reports.
    for x, y, z in product(*[group.items() for group in groups]):
        mask = x[0] | y[0] | z[0]
        if mask & DETECT != DETECT:
            continue
        size = sum(len(g[1][0]) for g in (x, y, z))
        detect = min(detect, size)
        if mask != ALL or size > optimum:
            continue
        if size < optimum:
            optimum, tests = size, []
        for paths in product(x[1], y[1], z[1]):
            tests.append("".join(sorted("".join(paths))))
    return Solution(tuple(sorted(tests)), detect if detect <= len(log) else None)
