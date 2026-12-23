"""Reconstruct what was printed and what schools still have on hand."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cache

DEPOT = "HQ"
SCRAP = "BIN"
Notice = dict[str, dict[str, int]]


@dataclass(frozen=True)
class Layout:
    name: str
    effective: int
    filed: int
    left: str
    right: str


@dataclass(frozen=True)
class Run:
    name: str
    printed: int
    layout: str
    copies: int


@dataclass(frozen=True)
class Ticket:
    name: str
    filed: int
    day: int
    run: str
    source: str
    destination: str
    copies: int


@dataclass(frozen=True)
class Register:
    through: int
    known: int
    withdrawn: tuple[str, ...]
    layouts: tuple[Layout, ...]
    runs: tuple[Run, ...]
    tickets: tuple[Ticket, ...]


@dataclass(frozen=True)
class Sheet:
    run: Run
    drawings: tuple[str, ...]
    tickets: tuple[Ticket, ...]


@dataclass(frozen=True)
class Delivery:
    balances: dict[str, int]
    accepted: tuple[str, ...]
    rejected: tuple[str, ...]

    @property
    def schools(self) -> dict[str, int]:
        return {site: q for site, q in self.balances.items() if site not in (DEPOT, SCRAP) and q > 0}


def _contents(book: Register):
    versions = defaultdict(list)
    for row in book.layouts:
        if row.filed <= book.known:
            versions[row.name].append(row)
    for stream in versions.values():
        stream.sort(key=lambda r: (r.effective, r.filed), reverse=True)

    @cache
    def expand(name: str, printed: int) -> frozenset[str]:
        if name.startswith("D"):
            return frozenset([name])
        for entry in versions[name]:
            if entry.effective <= printed:
                # Each component is resolved on the press date, including nested components.
                return expand(entry.left, printed) | expand(entry.right, printed)
        raise ValueError(f"missing layout {name} for day {printed}")

    return expand


def pending(book: Register) -> tuple[Ticket, ...]:
    fresh: dict[str, Ticket] = {}
    for t in book.tickets:
        if t.filed <= book.known and (t.name not in fresh or t.filed > fresh[t.name].filed):
            fresh[t.name] = t
    # A void or postponement cancels the earlier version before the date filter.
    return tuple(
        sorted(
            (t for t in fresh.values() if t.copies and t.day <= book.through), key=lambda t: (t.day, t.name)
        )
    )


def prepare(book: Register) -> tuple[Sheet, ...]:
    contents = _contents(book)
    groups = defaultdict(list)
    for ticket in pending(book):
        groups[ticket.run].append(ticket)
    return tuple(
        Sheet(run, tuple(sorted(contents(run.layout, run.printed))), tuple(groups[run.name]))
        for run in book.runs
    )


def replay(sheet: Sheet) -> Delivery:
    balances = Counter({DEPOT: sheet.run.copies})
    accepted = []
    rejected = []
    for ticket in sheet.tickets:
        if balances[ticket.source] < ticket.copies:
            rejected.append(ticket.name)
            continue
        balances[ticket.source] -= ticket.copies
        balances[ticket.destination] += ticket.copies
        accepted.append(ticket.name)
    return Delivery(dict(+balances), tuple(accepted), tuple(rejected))


def recall(sheets: tuple[Sheet, ...], withdrawn: tuple[str, ...]) -> Notice:
    return {s.run.name: replay(s).schools for s in sheets if not set(withdrawn).isdisjoint(s.drawings)}
