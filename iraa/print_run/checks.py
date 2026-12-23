"""Check the optimum independently by collecting every possible set of observations."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from itertools import combinations

from .desk import STOP


@dataclass(frozen=True)
class Audit:
    root: dict[str, int]
    fixed: int
    free_information: int


def _subsets(names: dict):
    for n in range(len(names) + 1):
        for keys in combinations(names, n):
            yield frozenset(keys)


def independent(facts: dict) -> Audit:
    """Group whole records by their visible columns, then work backwards by number of checks."""
    budget, checks, batches, records = (facts[k] for k in ("minutes", "checks", "batches", "records"))
    options = []
    for selection in _subsets(batches):
        cost = sum(batches[k][0] for k in selection)
        if cost <= budget:
            options.append((sum(batches[k][1] for k in selection), cost, selection))
    options.sort(key=lambda row: -row[0])

    @cache
    def leaf(rows: tuple[int, ...], left: int) -> int:
        shared = set.intersection(*(set(records[i][1]) for i in rows))
        for count, time, names in options:
            if time <= left and names <= shared:
                return count * len(rows)
        raise ValueError("empty hold should always fit")

    columns = {k: i for i, k in enumerate(sorted(checks))}
    price = {keys: sum(checks[k] for k in keys) for keys in _subsets(checks)}
    best = {}
    fixed = 0
    root = {}
    for seen, spent in reversed(price.items()):
        if spent > budget:
            continue
        groups = {}
        for i, (bits, _) in enumerate(records):
            signature = "".join(bits[columns[k]] for k in sorted(seen))
            groups.setdefault(signature, []).append(i)
        value = 0
        for group in groups.values():
            rows = tuple(group)
            choices = {STOP: leaf(rows, budget - spent)}
            value += choices[STOP]
            for k in checks.keys() - seen:
                nxt = seen | {k}
                if price[nxt] > budget:
                    continue
                parts = [tuple(i for i in rows if records[i][0][columns[k]] == bit) for bit in "01"]
                if all(parts):
                    choices[k] = sum(best[nxt, part] for part in parts)
            best[seen, rows] = max(choices.values())
            if not seen:
                root = choices
        fixed = max(fixed, value)
    return Audit(root, fixed, sum(leaf((i,), budget) for i in range(len(records))))


def replay(facts: dict, rule) -> tuple[int, int, int]:
    """Walk each record from the root, returning students, denied records and late records."""
    checks, batches = facts["checks"], facts["batches"]
    total = denied = late = 0
    reached = set()
    for bits, allowed in facts["records"]:
        path = ""
        node = rule
        elapsed = 0
        while isinstance(node, (list, tuple)):
            key, zero, one = node
            elapsed += checks[key]
            bit = bits[sorted(checks).index(key)]
            path += bit
            node = one if bit == "1" else zero
        if not isinstance(node, str) or not node:
            raise ValueError("bad leaf")
        reached.add(path)
        names = "" if node == "-" else node
        if len(set(names)) != len(names):
            raise ValueError("repeated batch")
        elapsed += sum(batches[k][0] for k in names)
        denied += not set(names) <= set(allowed)
        late += elapsed > facts["minutes"]
        total += sum(batches[k][1] for k in names)

    def leaves(item):
        if isinstance(item, str):
            return 1
        return leaves(item[1]) + leaves(item[2])

    if len(reached) != leaves(rule):
        raise ValueError("empty branch")
    return total, denied, late
