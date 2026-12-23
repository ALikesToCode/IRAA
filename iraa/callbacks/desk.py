"""Decide whether a changed queue has a full set of independent reviewers."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from string import ascii_uppercase

BASE = "1234"
UPDATES = "XY"
TICKETS = BASE + UPDATES
UNKNOWN = "?"


def _unique(value: str, allowed: str) -> bool:
    return type(value) is str and len(value) == len(set(value)) and set(value) <= set(allowed)


@dataclass(frozen=True)
class Contact:
    minutes: int
    early: str
    late: str

    def __post_init__(self) -> None:
        if type(self.minutes) is not int or not 1 <= self.minutes <= 4:
            raise ValueError("expected a contact time from one to four minutes")
        if not _unique(self.early, TICKETS) or not _unique(self.late, TICKETS):
            raise ValueError("expected two lists of tickets")
        if set(self.early) == set(self.late):
            raise ValueError("the two shifts must differ")


@dataclass(frozen=True)
class Queue:
    contacts: tuple[Contact, ...]

    def __post_init__(self) -> None:
        if (
            type(self.contacts) is not tuple
            or not 5 <= len(self.contacts) <= 7
            or not all(isinstance(item, Contact) for item in self.contacts)
        ):
            raise ValueError("expected five to seven reviewers")

    @property
    def people(self) -> str:
        return ascii_uppercase[: len(self.contacts)]

    @property
    def start(self) -> str:
        return UNKNOWN * len(self.contacts)

    def check(self, shifts: str, *, complete: bool = False) -> None:
        allowed = "EL" if complete else "EL?"
        if type(shifts) is not str or len(shifts) != len(self.contacts) or set(shifts) - set(allowed):
            raise ValueError("expected one shift per reviewer")

    def spent(self, shifts: str) -> int:
        self.check(shifts)
        return sum(c.minutes for c, s in zip(self.contacts, shifts, strict=True) if s != UNKNOWN)

    def graph(self, shifts: str, change: str, *, possible: bool) -> tuple[int, ...]:
        """Each ticket points to a set of reviewers, encoded as a bit mask."""
        self.check(shifts)
        tickets = jobs(change)
        masks = [0] * len(tickets)
        for i, (contact, shift) in enumerate(zip(self.contacts, shifts, strict=True)):
            for j, t in enumerate(tickets):
                e, l = t in contact.early, t in contact.late
                if {"E": e, "L": l, "?": (e or l) if possible else (e and l)}[shift]:
                    masks[j] |= 1 << i
        return tuple(masks)


def jobs(change: object) -> str:
    if type(change) is not str or change not in ("X", "Y"):
        raise ValueError("expected the new ticket X or Y")
    return BASE + change


def answer(shifts: str, index: int, value: str) -> str:
    if type(index) is not int or not 0 <= index < len(shifts) or shifts[index] != UNKNOWN:
        raise ValueError("expected an uncalled reviewer")
    if value not in ("E", "L"):
        raise ValueError("expected a shift")
    return shifts[:index] + value + shifts[index + 1 :]


def shortage(masks: tuple[int, ...]) -> tuple[int, ...]:
    """A group whose combined reviewer pool is smaller than the group proves a hold."""
    for n in range(1, len(masks) + 1):
        for group in combinations(range(len(masks)), n):
            pool = 0
            for i in group:
                pool |= masks[i]
            if pool.bit_count() < n:
                return group
    return ()


def settled(queue: Queue, shifts: str, change: str) -> bool:
    if not shortage(queue.graph(shifts, change, possible=False)):
        return True
    # A matching on the union is realizable. Each reviewer serves at most one
    # ticket, so the shifts needed by its edges can all hold at once.
    return bool(shortage(queue.graph(shifts, change, possible=True)))


def supported(queue: Queue, shifts: str, change: str, decision: object) -> bool:
    """Accept any proved assignment or any short group, including nonminimal evidence."""
    if not isinstance(decision, dict) or len(decision) != 1:
        return False
    tickets = jobs(change)
    if "assign" in decision:
        people = decision["assign"]
        if not isinstance(people, str) or not _unique(people, queue.people) or len(people) != len(tickets):
            return False
        masks = queue.graph(shifts, change, possible=False)
        return all(
            mask & (1 << queue.people.index(person)) for mask, person in zip(masks, people, strict=True)
        )
    held = decision.get("hold")
    if not isinstance(held, str) or not _unique(held, tickets) or not held:
        return False
    masks = queue.graph(shifts, change, possible=True)
    pool = 0
    for ticket in held:
        pool |= masks[tickets.index(ticket)]
    return pool.bit_count() < len(held)
