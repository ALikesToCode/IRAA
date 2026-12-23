"""Check the support policies by grouping subtrees by exact maximum time."""

from __future__ import annotations

from fractions import Fraction
from functools import cache
from itertools import product

from .triage import CHECKS, PANELS, Desk, Solution, replay
from .triage_cases import EDITS, SEEDS, SIZES, contrast, fixed_cost


def independent(desk: Desk) -> Solution:
    """Keep the minimum total and every tied policy for each attainable maximum."""
    facts = desk.facts()
    rows = tuple(range(len(desk.tickets)))

    @cache
    def costs(group: tuple[int, ...], opened: frozenset[str]) -> dict[int, tuple[int, list[str]]]:
        choices = {facts["tickets"][i][1] for i in group}
        if len(choices) == 1:
            return {0: (0, list(choices))}
        result: dict[int, tuple[int, list[str]]] = {}
        for j, (key, panel, price) in enumerate(facts["checks"]):
            left, right = (tuple(i for i in group if facts["tickets"][i][0][j] == b) for b in "01")
            if not left or not right:
                continue
            step = price + (0 if panel in opened else facts["opening"][panel])
            known = opened | {panel}
            for (a, (s, x)), (b, (t, y)) in product(costs(left, known).items(), costs(right, known).items()):
                worst = max(a, b) + step
                total = s + t + step * len(group)
                if worst not in result or total < result[worst][0]:
                    result[worst] = total, []
                if total == result[worst][0]:
                    result[worst][1].extend(key + l + r for l, r in product(x, y))
        # A slower subtree can tie after adding its sibling. Drop it only for a strictly worse sum.
        best = None
        for worst in sorted(result):
            if best is not None and result[worst][0] > best:
                del result[worst]
            else:
                best = result[worst][0]
        return result

    frontier = costs(rows, frozenset())
    costs.cache_clear()
    worst = min(frontier)
    total, trees = frontier[worst]
    return Solution(worst, total, tuple(sorted(trees)))


def greedy(desk: Desk, policy: str) -> str:
    """Choose an informative check, then stop as soon as the office is known."""

    def visit(group: tuple[tuple[str, str], ...], opened: str) -> str:
        offices = {office for _, office in group}
        if len(offices) == 1:
            return offices.pop()
        candidates = []
        for i, panel in enumerate(desk.panels):
            left, right = (tuple(r for r in group if r[0][i] == b) for b in "01")
            if not left or not right:
                continue
            step = desk.minutes[i] + (0 if panel in opened else desk.opening[PANELS.index(panel)])
            gain = sum(a[1] != b[1] for a in left for b in right)
            score = {"cheap": step, "balanced": abs(len(left) - len(right)), "gain": -Fraction(gain, step)}[
                policy
            ]
            candidates.append((score, i, left, right))
        _, col, first, second = min(candidates)
        seen = opened + desk.panels[col]
        return CHECKS[col] + visit(first, seen) + visit(second, seen)

    return visit(desk.tickets, "")


def audit() -> list[dict]:
    checked = []
    for seed, size, edit in product(SEEDS, SIZES, EDITS):
        draw, left, right = contrast(seed, size, edit)
        for side, table in enumerate((left, right)):
            desk, sol = table.desk, table.solution
            if independent(desk) != sol:
                raise ValueError("solvers disagree")
            for tree in sol.trees:
                seen = replay(desk, tree)
                if not seen or seen.wrong or seen.cost != (sol.worst, sol.total):
                    raise ValueError("invalid optimal tree")
            checked.append(
                {
                    "seed": seed,
                    "size": size,
                    "edit": edit,
                    "side": side,
                    "draw": draw,
                    "worst": sol.worst,
                    "total": sol.total,
                    "optimal_trees": len(sol.trees),
                    "fixed": fixed_cost(desk),
                }
            )
    return checked
