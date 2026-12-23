"""Price a sequence of calls that guarantees a documented release decision."""

from __future__ import annotations

from itertools import combinations, product

from .desk import UNKNOWN, UPDATES, Queue, answer, settled


class Search:
    def __init__(self, queue: Queue):
        self.queue = queue
        self._prices: dict[tuple[str, str | None], int] = {}
        self._proof: dict[tuple[str, str], bool] = {}

    def done(self, shifts: str, change: str) -> bool:
        key = (shifts, change)
        if key not in self._proof:
            self._proof[key] = settled(self.queue, shifts, change)
        return self._proof[key]

    def costs(self, shifts: str, change: str | None = None) -> dict[str, int]:
        """Include the opening call in the budget. The new ticket arrives with its reply."""
        self.queue.check(shifts)
        if change is None and shifts != self.queue.start:
            raise ValueError("the first reply includes the ticket change")
        if change is not None and self.done(shifts, change):
            return {}
        changes = UPDATES if change is None else change
        costs = {}
        for i, person in enumerate(self.queue.people):
            if shifts[i] != UNKNOWN:
                continue
            cost = self.queue.contacts[i].minutes
            costs[person] = cost + max(
                self.remaining(answer(shifts, i, value), ticket) for value in "EL" for ticket in changes
            )
        return costs

    def remaining(self, shifts: str, change: str | None = None) -> int:
        """Minimize the worst case, allowing later calls to depend on earlier replies."""
        key = (shifts, change)
        if key not in self._prices:
            costs = self.costs(shifts, change)
            self._prices[key] = min(costs.values(), default=0)
        return self._prices[key]

    def _fixed(self, shifts: str, change: str, limit: int) -> bool:
        free = [i for i, value in enumerate(shifts) if value == UNKNOWN]
        for count in range(len(free) + 1):
            for group in combinations(free, count):
                if sum(self.queue.contacts[i].minutes for i in group) > limit:
                    continue
                for values in product("EL", repeat=count):
                    known = list(shifts)
                    for index, value in zip(group, values, strict=True):
                        known[index] = value
                    if not self.done("".join(known), change):
                        break
                else:
                    return True
        return False

    def one_batch_after_update(self, limit: int) -> bool:
        """Can the dispatcher fix every remaining call after hearing the first reply?"""
        for person, price in self.costs(self.queue.start).items():
            if price > limit:
                continue
            i = self.queue.people.index(person)
            left = limit - self.queue.contacts[i].minutes
            if all(self._fixed(answer(self.queue.start, i, v), t, left) for v in "EL" for t in UPDATES):
                return True
        return False
