"""Check the order counts with a direct enumeration over room memberships."""

from __future__ import annotations

from math import factorial

from .booking import DESKS, OUTCOMES, PEOPLE, Record, replay
from .booking_cases import CONTRASTS, DEPTHS, PICKS, SEEDS, contrast


def enumerate_orders(record: Record) -> dict[str, int]:
    """Try each interleaving, pruning only on an observed receipt that already disagrees."""

    def groups(state: str) -> dict[str, set[str]]:
        return {room: {p for p, r in zip(PEOPLE, state, strict=True) if r == room} for room in "-XY"}

    rooms = groups(record.start)
    goal = groups(record.end)
    limits = {"-": len(PEOPLE), "X": record.capacity[0], "Y": record.capacity[1]}
    left = [list(reversed(log)) for log in record.logs]
    target_desk, offset = record.target
    after_target = len(record.logs[target_desk]) - offset - 1
    counts = {outcome: 0 for outcome in OUTCOMES}

    def walk(result: str) -> None:
        if not any(left):
            if rooms == goal:
                counts[result] += 1
            return
        for desk, entries in enumerate(left):
            if not entries:
                continue
            row = entries.pop()
            source, destination = rooms[row.before], rooms[row.after]
            moved = row.person in source and len(destination) < limits[row.after]
            if row.receipt == ("0" if moved else "1"):
                entries.append(row)
                continue
            if moved:
                source.remove(row.person)
                destination.add(row.person)
            target = desk == target_desk and len(entries) == after_target
            walk(("changed" if moved else "unchanged") if target else result)
            if moved:
                destination.remove(row.person)
                source.add(row.person)
            entries.append(row)

    walk("")
    return counts


def _difference(a: Record, b: Record) -> None:
    if (a.capacity, a.start, a.end, a.target) != (b.capacity, b.start, b.end, b.target):
        raise ValueError("expected shared rosters and target")
    changes = []
    for desk, (u, v) in enumerate(zip(a.logs, b.logs, strict=True)):
        for x, y in zip(u, v, strict=True):
            if (x.person, x.before, x.after) != (y.person, y.before, y.after):
                raise ValueError("booking requests differ")
            if x.receipt != y.receipt:
                changes.append((desk, x.person, {x.receipt, y.receipt}))
    if len(changes) != 1:
        raise ValueError("expected one changed receipt")
    desk, person, values = changes[0]
    d, i = a.target
    if desk == d or person == a.logs[d][i].person or values != {"0", "1"}:
        raise ValueError("expected both results for another person at another desk")


def audit(*, search: bool = False) -> dict:
    counts = {}
    seen: set[Record] = set()
    for depth in DEPTHS:
        orders = []
        examples = []
        for seed in SEEDS:
            for kind, expected in enumerate(CONTRASTS):
                result = contrast(seed, depth, kind, search=search)
                draw, first, second = result
                if draw != PICKS[seed, depth, kind] or (first.verdict, second.verdict) != expected:
                    raise ValueError("booking draw or outcomes changed")
                _difference(first.record, second.record)
                for puzzle in (first, second):
                    record = puzzle.record
                    if record in seen:
                        raise ValueError("duplicate booking record")
                    seen.add(record)
                    actual = enumerate_orders(record)
                    if actual != {name: r.count for name, r in puzzle.results.items()}:
                        raise ValueError("order counts disagree")
                    for name, r in puzzle.results.items():
                        if r.count and replay(record, r.example) != name:
                            raise ValueError("example does not replay")
                    orders.append(sum(actual.values()))
                    examples.extend(n for n in actual.values() if n)
        counts[str(depth)] = {
            "records": len(orders),
            "possible_orders": factorial(len(DESKS) * depth) // factorial(depth) ** len(DESKS),
            "valid_orders": [min(orders), max(orders)],
            "witnesses_required": len(examples),
            "orders_per_possible_outcome": [min(examples), max(examples)],
        }
    return {"search": search, "depths": counts}
