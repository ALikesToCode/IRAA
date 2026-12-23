"""Independent replay from public data, with no dependence on the schedule compiler."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True)
class Audit:
    endings: dict[tuple[int, ...], int]
    choices: dict[str, tuple[int, int]]
    examples: tuple[str, ...]


def _orders(width: int):
    """Place desk A, then B in the remaining positions. The rest belong to C."""
    slots = range(width * 3)
    for a in combinations(slots, width):
        free = [i for i in slots if i not in a]
        for b in combinations(free, width):
            yield "".join("A" if i in a else "B" if i in b else "C" for i in slots)


def _replay(facts: dict, order: str) -> tuple[tuple[int, ...], int]:
    bins = dict(zip("WXYZ", facts["opening"], strict=True))
    caps = dict(zip("WXYZ", facts["capacity"], strict=True))
    index = {}
    for pos, d in enumerate(order):
        name = d + str(order.count(d, 0, pos + 1))
        index[name] = pos
        move = facts["moves"][name]
        src, dst = move[:2]
        qty = int(move[2:])
        if min(bins[src], caps[dst] - bins[dst]) >= qty:
            bins[src] -= qty
            bins[dst] += qty
    violations = 0
    for i, gate in enumerate(sorted(facts["gates"])):
        x, y = facts["gates"][gate].split("<")
        if index[x] > index[y]:
            violations |= 1 << i
    return tuple(bins.values()), violations


def _subset_counts(counts: list[int], gates: int) -> None:
    # An order is permitted if its violated gates are a subset of the inactive gates.
    for bit in range(gates):
        step = 1 << bit
        for block in range(0, len(counts), 2 * step):
            for i in range(block, block + step):
                counts[i + step] += counts[i]


def independent(facts: dict) -> Audit:
    """Count all orders and failures independently for every affordable set of waits."""
    names = sorted(facts["gates"])
    goal = tuple(facts["target"])
    total = [0] * (1 << len(names))
    missed = [0] * len(total)
    current = sum(1 << names.index(key) for key in facts["proposed"])
    examples = []
    endings: dict[tuple[int, ...], int] = {}
    for rank, order in enumerate(sorted(_orders(len(facts["moves"]) // 3))):
        stock, broken = _replay(facts, order)
        endings[stock] = endings.get(stock, 0) | (1 << rank)
        total[broken] += 1
        if stock != goal:
            missed[broken] += 1
            if not current & broken:
                examples.append(order)
    _subset_counts(total, len(names))
    _subset_counts(missed, len(names))
    choices = {}
    for size in range(facts["limit"] + 1):
        for active in combinations(names, size):
            inactive = sum(1 << i for i, g in enumerate(names) if g not in active)
            choices["".join(active)] = (total[inactive], missed[inactive])
    return Audit(endings, choices, tuple(examples))
