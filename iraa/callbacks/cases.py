"""Find desk exercises where the new ticket matters and a fixed call list can fall short."""

from __future__ import annotations

from itertools import product
from random import Random

from .desk import TICKETS, Contact, Queue, shortage
from .search import Search


def draw(seed: int) -> Queue:
    if type(seed) is not int or seed < 0:
        raise ValueError("expected a nonnegative integer")
    rng = Random(seed)

    def shift() -> str:
        return "".join(ticket for ticket in TICKETS if rng.random() < 0.32)

    shifts = []
    for _ in range(7):
        early = late = shift()
        while early == late:
            late = shift()
        shifts.append((early, late))
    return Queue(tuple(Contact(rng.randint(1, 4), e, l) for e, l in shifts))


def switches(queue: Queue) -> tuple[str, ...]:
    """List rosters where replacing just the last ticket changes feasibility."""

    def blocked(shifts: str, change: str) -> bool:
        return bool(shortage(queue.graph(shifts, change, possible=True)))

    rows = map("".join, product("EL", repeat=len(queue.people)))
    return tuple(s for s in rows if blocked(s, "X") != blocked(s, "Y"))


def qualifies(search: Search) -> bool:
    q = search.queue
    if any(search.done(q.start, change) for change in "XY"):
        return False
    costs = list(search.costs(q.start).values())
    budget = min(costs)
    return costs.count(budget) <= 2 and len(switches(q)) >= 4 and not search.one_batch_after_update(budget)
