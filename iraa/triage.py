"""Choose the next check on a workshop support ticket before its symptoms are known."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from itertools import product

CHECKS = "ABCDEFGHI"
OFFICES = "XYZ"
PANELS = "KLM"


@dataclass(frozen=True)
class Desk:
    opening: tuple[int, ...]
    panels: str
    minutes: tuple[int, ...]
    tickets: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if len(self.opening) != len(PANELS) or not 1 <= len(self.minutes) <= len(CHECKS):
            raise ValueError("unexpected number of panels or checks")
        if len(self.panels) != len(self.minutes) or set(self.panels) - set(PANELS):
            raise ValueError("missing or unknown panel")
        if any(type(t) is not int or t < 0 for t in self.opening + self.minutes) or not all(self.minutes):
            raise ValueError("checks take positive whole minutes and opening times cannot be negative")
        if not self.tickets or len(dict(self.tickets)) != len(self.tickets):
            raise ValueError("expected distinct ticket signatures")
        for bits, office in self.tickets:
            if len(bits) != len(self.minutes) or set(bits) - set("01") or office not in tuple(OFFICES):
                raise ValueError("invalid reading or office")

    def facts(self) -> dict:
        return {
            "opening": dict(zip(PANELS, self.opening, strict=True)),
            "checks": [[CHECKS[i], panel, self.minutes[i]] for i, panel in enumerate(self.panels)],
            "tickets": [list(t) for t in self.tickets],
        }


@dataclass(frozen=True)
class Replay:
    wrong: tuple[int, ...]
    minutes: tuple[int, ...]

    @property
    def cost(self) -> tuple[int, int]:
        return max(self.minutes), sum(self.minutes)


def replay(desk: Desk, tree: str) -> Replay | None:
    """Every branch has to cover a ticket. This also bounds the recursion depth by the number of checks."""
    symbols = iter(tree)
    minutes = [0] * len(desk.tickets)
    wrong = []

    def visit(rows: list[int], opened: str) -> bool:
        symbol = next(symbols, "")
        if not symbol or not rows:
            return False
        if symbol in OFFICES:
            wrong.extend(r for r in rows if desk.tickets[r][1] != symbol)
            return True
        col = CHECKS.find(symbol)
        if col < 0 or col >= len(desk.minutes):
            return False
        panel = desk.panels[col]
        fee = 0 if panel in opened else desk.opening[PANELS.index(panel)]
        branches: tuple[list[int], list[int]] = ([], [])
        for r in rows:
            branches[int(desk.tickets[r][0][col])].append(r)
            minutes[r] += fee + desk.minutes[col]
        return all(branches) and all(visit(part, opened + panel) for part in branches)

    if not visit(list(range(len(desk.tickets))), "") or next(symbols, None) is not None:
        return None
    return Replay(tuple(sorted(wrong)), tuple(minutes))


@dataclass(frozen=True)
class Solution:
    worst: int
    total: int
    trees: tuple[str, ...]

    @property
    def roots(self) -> set[str]:
        return {t[0] for t in self.trees}


def solve(desk: Desk) -> Solution:
    """Find the smallest worst case first. Both branches can then spend up to that bound."""
    all_rows = (1 << len(desk.tickets)) - 1
    ones = [
        sum(1 << r for r, (bits, _) in enumerate(desk.tickets) if bits[i] == "1")
        for i in range(len(desk.minutes))
    ]
    offices = {x: sum(1 << r for r, (_, office) in enumerate(desk.tickets) if office == x) for x in OFFICES}
    panels = [PANELS.index(panel) for panel in desk.panels]

    @cache
    def leaf(rows: int) -> str:
        return next((x for x, mask in offices.items() if rows & mask == rows), "")

    def moves(rows: int, opened: int):
        for i, mask in enumerate(ones):
            right = rows & mask
            if not right or right == rows:
                continue
            panel = panels[i]
            fee = 0 if opened & (1 << panel) else desk.opening[panel]
            yield CHECKS[i], desk.minutes[i] + fee, opened | (1 << panel), rows ^ right, right

    @cache
    def worst(rows: int, opened: int) -> int:
        if leaf(rows):
            return 0
        return min(t + max(worst(a, seen), worst(b, seen)) for _, t, seen, a, b in moves(rows, opened))

    @cache
    def fastest(rows: int, opened: int, limit: int) -> tuple[int, tuple[str, ...]]:
        if office := leaf(rows):
            return 0, (office,)
        best = limit * rows.bit_count() + 1
        trees: list[str] = []
        for check, t, seen, a, b in moves(rows, opened):
            if t + max(worst(a, seen), worst(b, seen)) > limit:
                continue
            left, first = fastest(a, seen, limit - t)
            right, second = fastest(b, seen, limit - t)
            total = t * rows.bit_count() + left + right
            if total < best:
                best = total
                trees.clear()
            if total == best:
                trees.extend(check + x + y for x, y in product(first, second))
        return best, tuple(trees)

    cap = worst(all_rows, 0)
    total, trees = fastest(all_rows, 0, cap)
    worst.cache_clear()
    leaf.cache_clear()
    fastest.cache_clear()
    return Solution(cap, total, trees)
