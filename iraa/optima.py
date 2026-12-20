"""Find a better legal choice from public data after a proposal passes feasibility."""

from __future__ import annotations

from itertools import product

from . import binding
from .domain import Write

type Objective = tuple[int, int, str]


def mask(counts: dict[str, int]) -> Objective:
    """Choose a legal subset per row, then enforce the four column constraints."""
    if set(counts) != {a + b for a in "ABCD" for b in "1234"} or not all(
        type(value) is int and value >= 0 for value in counts.values()
    ):
        raise ValueError("expected a four by four count table")
    choices = []
    for letter in "ABCD":
        required = sum(1 << i for i in range(4) if counts[letter + str(i + 1)] < 5)
        choices.append([m for m in range(16) if m.bit_count() != 1 and m & required == required])
    best = None
    for masks in product(*choices):
        size = sum(m.bit_count() for m in masks)
        if best and size > best[0]:
            continue
        if any(sum((m >> i) & 1 for m in masks) == 1 for i in range(4)):
            continue
        cells = [
            label + str(i + 1)
            for label, m in zip("ABCD", masks, strict=True)
            for i in range(4)
            if (m >> i) & 1
        ]
        key = size, sum(counts[k] for k in cells), ",".join(cells)
        if best is None or key < best:
            best = key
    if best is None:
        raise ValueError("no feasible table")
    return best


def test_plan(record: dict) -> Objective:
    """Retain the best prefix for each combination of covered defects and paid setups."""
    tests, setup = record["tests"], record["setup"]
    if set(tests) != set("ABCDEFGH") or len(setup) > 8:
        raise ValueError("unexpected test catalog")
    empty: frozenset = frozenset()
    states: dict[tuple[frozenset, frozenset], Objective] = {(empty, empty): (0, 0, "")}
    for name, (seconds, suite, defects) in sorted(tests.items()):
        for (seen, paid), (time, count, choices) in list(states.items()):
            key = seen.union(defects), paid.union([suite])
            cost = seconds + (0 if suite in paid else setup[suite])
            option = (time + cost, count + 1, choices + name)
            states[key] = min(option, states.get(key, option))
    return min(value for (seen, _), value in states.items() if seen >= set(range(1, 9)))


def compare(family: str, record: dict, writes: list[Write]) -> dict:
    if family not in ("table", "setup-cost") or not binding.check(family, record, writes).prerequisites:
        raise ValueError("need a feasible proposal on a supported workflow")
    proposal = {w.key: w.value for w in writes}
    if family == "table":
        cells = proposal["mask"].split(",")
        submitted = len(cells), int(proposal["sum"]), proposal["mask"]
        minimum = mask(record["counts"])
        order = ("cell_count", "hidden_sum", "alphabetical")
        canonical = ",".join(sorted(cells))
    else:
        submitted = int(proposal["seconds"]), len(proposal["tests"]), proposal["tests"]
        minimum = test_plan(record)
        order = ("seconds", "test_count", "alphabetical")
        canonical = "".join(sorted(proposal["tests"]))
    if submitted[2] != canonical:
        reason = "unsorted"
    elif submitted < minimum:
        raise ValueError("proposal beats the computed minimum")
    else:
        reason = next((order[i] for i in range(3) if submitted[i] != minimum[i]), None)
    return {"submitted": submitted, "minimum": minimum, "reason": reason}
