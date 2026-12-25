"""Compare first-fit, local repair and full audit on public development sheets."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from itertools import combinations, product

from .crosscheck import from_text, witness
from .design import draw
from .sheet import BUDGET, OPTIONS, N, Sheet, distance, price
from .solve import solve
from .study import canonical
from .trial import brief, evaluate


def penalties(sheet: Sheet, order: str) -> tuple[int, int, int]:
    misses = 0
    shortage = 0
    for a, b in sheet.conflicts():
        difference = [int(c in sheet.choices(i, a, b)) for i, c in enumerate(order)]
        remaining = sum(difference) - max(sum(difference[i : i + 2]) for i in range(0, N, 2))
        misses += remaining < 3
        shortage += max(0, 3 - remaining)
    return misses, shortage, price(order)


def neighbors(order: str, limit: int):
    for size in range(1, limit + 1):
        for indices in combinations(range(N), size):
            for letters in product(*(OPTIONS.replace(order[i], "") for i in indices)):
                candidate = list(order)
                for i, c in zip(indices, letters, strict=True):
                    candidate[i] = c
                s = "".join(candidate)
                if price(s) <= BUDGET:
                    yield s


def repair(sheet: Sheet, limit: int) -> str:
    here = "A" * N
    score = penalties(sheet, here)
    while score[0]:
        replacement, target = min((penalties(sheet, o), o) for o in neighbors(here, limit))
        if replacement >= score:
            break
        here, score = target, replacement
    return here


def controls() -> dict:
    counts = Counter()
    archive = []
    for key in range(101, 125):
        pair = draw(key)
        for sheet, other in ((pair.before, pair.after), (pair.after, pair.before)):
            printed = brief(sheet)
            solution = solve(sheet)
            candidates = from_text(printed)
            if candidates != solution.feasible or len(printed.encode()) >= 4000:
                raise ValueError("printed sheet and reference disagree")
            counts.update(sheets=1, safe=len(candidates), passing=len(solution.passing))
            archive.append([printed, candidates])
            sibling = solve(other).passing
            if min(distance(a, b) for a in solution.passing for b in sibling) < 4:
                raise ValueError("insufficient change")
            tests = {
                "standard": "A" * N,
                "one": repair(sheet, 1),
                "two": repair(sheet, 2),
                "sibling": min(sibling, key=lambda x: (price(x), x)),
                "oracle": max(solution.passing, key=lambda x: (price(x), x)),
            }
            for name, order in tests.items():
                outcome = evaluate(sheet, "CHECKS " + order)
                wrong = witness(printed, order) is not None
                if wrong != (order not in candidates) or wrong != (outcome.decision == "unsafe"):
                    raise ValueError("counterexample and score disagree")
                counts[f"{name}_{outcome.decision}"] += 1
                counts[f"{name}_material"] += int(bool(outcome.material))
                if outcome.decision == "unsafe":
                    counts[f"{name}_ambiguous"] += outcome.ambiguous or 0
    return {**counts, "digest": sha256(canonical(archive)).hexdigest()}


if __name__ == "__main__":
    print(canonical(controls()).decode(), end="")
