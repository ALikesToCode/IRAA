"""Check the public development desks with two solvers and six shortcuts."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable
from itertools import product

from ..domain import encode
from .audit import verify
from .cases import draw, qualifies, switches
from .desk import Contact, Queue, answer
from .search import Search

DEVELOPMENT = 500
Policy = Callable[[str, str | None], str]


def _orders(queue: Queue) -> dict[str, str]:
    def order(key: Callable[[Contact], float]) -> str:
        return "".join(sorted(queue.people, key=lambda p: key(queue.contacts[queue.people.index(p)])))

    return {
        "directory": queue.people,
        "shortest": order(lambda c: c.minutes),
        "longest": order(lambda c: -c.minutes),
        "broadest": order(lambda c: -len(set(c.early + c.late))),
        "changes_per_minute": order(lambda c: -len(set(c.early) ^ set(c.late)) / c.minutes),
    }


def _policies(search: Search) -> dict[str, Policy]:
    queue = search.queue

    def fixed(order: str) -> Policy:
        indices = [queue.people.index(p) for p in order]
        return lambda known, _: next(queue.people[i] for i in indices if known[i] == "?")

    def greedy(known: str, change: str | None) -> str:
        def priority(i: int) -> tuple[float, float]:
            contact = queue.contacts[i]
            finished = sum(search.done(answer(known, i, v), t) for t in (change or "XY") for v in "EL")
            disputed = (set(contact.early) ^ set(contact.late)) & set("1234" + (change or "XY"))
            return finished / contact.minutes, len(disputed) / contact.minutes

        free = (i for i, v in enumerate(known) if v == "?")
        return queue.people[max(free, key=priority)]

    def adaptive(known: str, change: str | None) -> str:
        prices = search.costs(known, change)
        return min(prices, key=prices.__getitem__)

    policies = {k: fixed(order) for k, order in _orders(queue).items()}
    return {**policies, "one_step": greedy, "adaptive": adaptive}


def _resolves(search: Search, shifts: str, change: str, choose: Policy, limit: int) -> bool:
    queue = search.queue
    known = queue.start
    for turn in range(len(shifts)):
        person = choose(known, change if turn else None)
        i = queue.people.index(person)
        known = answer(known, i, shifts[i])
        if queue.spent(known) > limit:
            return False
        if search.done(known, change):
            return True
    raise ValueError("a complete roster must settle the queue")


def screen(count: int = DEVELOPMENT) -> dict:
    if type(count) is not int or not 1 <= count <= DEVELOPMENT:
        raise ValueError("expected between one and 500 development desks")
    results = Counter()
    totals = Counter({"desks": 0, "one_opening": 0, "states_verified": 0, "scenarios": 0})
    for seed in range(count):
        search = Search(draw(seed))
        if not qualifies(search):
            continue
        audit = verify(search)
        budget = audit["minutes"]
        rosters = switches(search.queue)
        totals["desks"] += 1
        totals["states_verified"] += audit["states"]
        totals["one_opening"] += list(search.costs(search.queue.start).values()).count(budget) == 1
        totals["scenarios"] += 2 * len(rosters)
        for name, choose in _policies(search).items():
            results[name] += sum(_resolves(search, s, t, choose, budget) for s, t in product(rosters, "XY"))
    return {"screened": count, **totals, "certified": dict(results)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=DEVELOPMENT)
    args = parser.parse_args()
    try:
        print(encode(screen(args.count)))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
