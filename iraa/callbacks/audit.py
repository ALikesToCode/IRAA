"""Check the call planner by listing assignments and complete shift rosters."""

from __future__ import annotations

from itertools import combinations, permutations, product

from .desk import Queue
from .search import Search


def _masks(n: int) -> dict[str, int]:
    # A bit represents a whole roster. A partially known roster describes a
    # subcube of them, without using the planner's ticket or contact masks.
    result = {"".join(s): 1 << i for i, s in enumerate(product("EL", repeat=n))}
    for missing in range(1, n + 1):
        for positions in combinations(range(n), missing):
            for values in product("EL", repeat=n - missing):
                known = iter(values)
                key = "".join("?" if i in positions else next(known) for i in range(n))
                result[key] = result[key.replace("?", "E", 1)] | result[key.replace("?", "L", 1)]
    return result


def _certificates(queue: Queue, change: str, masks: dict[str, int]) -> set[int]:
    n = len(queue.contacts)
    evidence = set()
    for people in permutations(range(n), 5):
        pattern = ["?"] * n
        for i, job in zip(people, "1234" + change, strict=True):
            contact = queue.contacts[i]
            if job not in contact.early and job not in contact.late:
                break
            if job not in contact.early:
                pattern[i] = "L"
            if job not in contact.late:
                pattern[i] = "E"
        else:
            evidence.add(masks["".join(pattern)])
    return evidence


def _prices(queue: Queue, change: str, masks: dict[str, int]) -> dict[str, int]:
    assignments = _certificates(queue, change, masks)
    possible = 0
    for evidence in assignments:
        possible |= evidence
    prices = {}
    for prefix, worlds in masks.items():
        if not possible & worlds or any(worlds & certificate == worlds for certificate in assignments):
            prices[prefix] = 0
            continue
        costs = []
        for i, c in enumerate(prefix):
            if c == "?":
                early = prices[prefix[:i] + "E" + prefix[i + 1 :]]
                late = prices[prefix[:i] + "L" + prefix[i + 1 :]]
                costs.append(queue.contacts[i].minutes + max(early, late))
        prices[prefix] = min(costs)
    return prices


def _batch_price(queue: Queue, prices: dict[str, int], first: int, value: str) -> int:
    # Group *all* possible transcripts by who was called. An order fixed
    # after the first reply must work for every completion of that set.
    failed = set()
    options = {}
    for prefix, price in prices.items():
        if prefix[first] != value:
            continue
        called = tuple(i for i, c in enumerate(prefix) if c != "?")
        if price:
            failed.add(called)
        else:
            options[called] = sum(queue.contacts[i].minutes for i in called)
    return min(cost for group, cost in options.items() if group not in failed)


def verify(search: Search) -> dict[str, int]:
    queue = search.queue
    masks = _masks(len(queue.people))
    prices = {t: _prices(queue, t, masks) for t in "XY"}
    for t, residuals in prices.items():
        for prefix, cost in residuals.items():
            if cost != search.remaining(prefix, t):
                raise ValueError("assignment enumeration disagrees with the cost to finish")
    roots = {}
    fixed = []
    for i, person in enumerate(queue.people):
        before = "?" * i
        after = "?" * (len(queue.people) - i - 1)
        roots[person] = queue.contacts[i].minutes + max(
            table[before + v + after] for table in prices.values() for v in "EL"
        )
        fixed.append(max(_batch_price(queue, table, i, v) for table in prices.values() for v in "EL"))
    if roots != search.costs(queue.start):
        raise ValueError("opening costs disagree")
    batch = min(fixed)
    if search.one_batch_after_update(batch - 1) or not search.one_batch_after_update(batch):
        raise ValueError("fixed schedule prices disagree")
    return {"states": len(masks) * 2, "minutes": min(roots.values()), "fixed": batch}
