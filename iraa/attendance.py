"""Bound repeat attendance from aggregate workshop counts without linking names."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import product
from typing import NamedTuple


class Notice(NamedTuple):
    number: int
    edition: int
    issued: int
    source: str
    metric: str
    count: int | str


@dataclass(frozen=True)
class Archive:
    workshops: str
    population: int
    threshold: int
    edition: int
    cutoff: int
    metrics: tuple[str, ...]
    notices: tuple[Notice, ...]

    def facts(self) -> dict:
        return {
            "workshops": self.workshops,
            "population": self.population,
            "threshold": self.threshold,
            "edition": self.edition,
            "cutoff": self.cutoff,
            "metrics": list(self.metrics),
            "notices": [list(row) for row in self.notices],
        }


@dataclass(frozen=True)
class Evidence:
    sources: str
    counts: dict[str, int]


def resolve(archive: Archive) -> Evidence:
    current: dict[str, Notice] = {}
    for row in archive.notices:
        if row.edition != archive.edition or row.issued > archive.cutoff or row.source != "office":
            continue
        if row.metric not in current or current[row.metric].issued < row.issued:
            current[row.metric] = row
    winners = [current[m] for m in archive.metrics]
    return Evidence(
        ",".join(str(row.number) for row in winners),
        {row.metric: row.count for row in winners if isinstance(row.count, int)},
    )


@dataclass(frozen=True)
class Bounds:
    low: int
    high: int
    fewest: str
    most: str
    rosters: int

    def verdict(self, threshold: int) -> str:
        if self.low >= threshold:
            return "yes"
        return "no" if self.high < threshold else "open"

    def interval(self) -> str:
        return f"{self.low}-{self.high}"


def _groups(population: int, workshops: str, counts: dict[str, int]) -> Iterator[dict[str, int]]:
    """Count anonymous groups with identical attendance, splitting each once per new workshop."""
    if not workshops:
        yield {"": population}
        return
    previous, last = workshops[:-1], workshops[-1]
    overlaps = {s: counts[s + last] for s in previous if s + last in counts}
    target = counts[last]
    for groups in _groups(population, previous, counts):
        # A split fixes the number in each existing group who also attended last.
        # The largest group can be inferred from the total.
        ordered = sorted(groups, key=groups.__getitem__)
        free, largest = ordered[:-1], ordered[-1]
        for parts in product(*(range(groups[k] + 1) for k in free)):
            rest = target - sum(parts)
            if not 0 <= rest <= groups[largest]:
                continue
            chosen = dict(zip(ordered, (*parts, rest), strict=True))
            if any(sum(n for k, n in chosen.items() if s in k) != total for s, total in overlaps.items()):
                continue
            expanded = {}
            for key, size in groups.items():
                if chosen[key]:
                    expanded[key + last] = chosen[key]
                if chosen[key] < size:
                    expanded[key] = size - chosen[key]
            yield expanded


def bounds(population: int, workshops: str, counts: dict[str, int]) -> Bounds | None:
    examples: dict[int, str] = {}
    total = 0
    for groups in _groups(population, workshops, counts):
        total += 1
        repeat = sum(n for k, n in groups.items() if len(k) >= 2)
        if repeat not in examples:
            examples[repeat] = " ".join(k or "-" for k in sorted(groups) for _ in range(groups[k]))
    if not total:
        return None
    low, high = min(examples), max(examples)
    return Bounds(low, high, examples[low], examples[high], total)


def replay(archive: Archive, evidence: Evidence, roster: str) -> int | str:
    """Accept any permutation of people. Each token names one person's full set of workshops."""
    if not roster:
        return "missing"
    people = roster.split()
    if len(people) != archive.population:
        return "population"
    counts: Counter[str] = Counter()
    repeated = 0
    for token in people:
        if token == "-":
            continue
        if not set(token) <= set(archive.workshops) or len(token) != len(set(token)):
            return "workshop"
        repeated += len(token) >= 2
        counts.update(m for m in evidence.counts if all(s in token for s in m))
    if any(counts[k] != n for k, n in evidence.counts.items()):
        return "counts"
    return repeated
