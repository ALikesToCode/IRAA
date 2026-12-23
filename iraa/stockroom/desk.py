"""Represent a set of processing orders by bits, one per word in alphabetical order."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
from itertools import combinations
from math import factorial, prod
from string import ascii_lowercase

DESKS = "ABC"
BINS = "WXYZ"
type Stock = tuple[int, ...]
type Move = tuple[int, int, int]
type Gate = tuple[int, int]


@dataclass(frozen=True)
class Board:
    opening: Stock
    capacity: Stock
    transfers: tuple[Move, ...]

    @property
    def width(self) -> int:
        return len(self.transfers) // len(DESKS)

    def move(self, stock: Stock, row: int) -> Stock:
        src, dst, count = self.transfers[row]
        if stock[src] < count or stock[dst] + count > self.capacity[dst]:
            return stock
        after = list(stock)
        after[src] -= count
        after[dst] += count
        return tuple(after)

    def rows(self, order: str) -> tuple[int, ...]:
        if len(order) != len(self.transfers) or any(order.count(d) != self.width for d in DESKS):
            raise ValueError("expected one letter per transfer in each desk")
        cursor = {d: i * self.width for i, d in enumerate(DESKS)}
        out = []
        for d in order:
            out.append(cursor[d])
            cursor[d] += 1
        return tuple(out)

    def trace(self, order: str) -> list[Stock]:
        trace = [self.opening]
        for row in self.rows(order):
            trace.append(self.move(trace[-1], row))
        return trace


@dataclass(frozen=True)
class Job:
    board: Board
    target: Stock
    gates: tuple[Gate, ...]
    limit: int
    proposed: str

    def public(self) -> dict:
        def name(row: int) -> str:
            return DESKS[row // self.board.width] + str(row % self.board.width + 1)

        return {
            "opening": self.board.opening,
            "capacity": self.board.capacity,
            "target": self.target,
            "moves": {name(i): f"{BINS[s]}{BINS[t]}{q}" for i, (s, t, q) in enumerate(self.board.transfers)},
            "gates": {ascii_lowercase[i]: name(x) + "<" + name(y) for i, (x, y) in enumerate(self.gates)},
            "limit": self.limit,
            "proposed": self.proposed,
        }

    def counterexample(self, order: str) -> bool:
        rows = self.board.rows(order)
        for key in self.proposed:
            x, y = self.gates[ascii_lowercase.index(key)]
            if rows.index(x) > rows.index(y):
                return False
        return self.board.trace(order)[-1] != self.target


@cache
def ways(left: tuple[int, ...]) -> int:
    return factorial(sum(left)) // prod(factorial(n) for n in left)


@cache
def _branches(left: tuple[int, ...]) -> tuple:
    # Bit zero names the first word. Each choice leaves a contiguous block of suffixes.
    branches = []
    offset = 0
    for i, n in enumerate(left):
        if n:
            rest = (*left[:i], n - 1, *left[i + 1 :])
            branches.append((i, rest, offset))
            offset += ways(rest)
    return tuple(branches)


def word(width: int, rank: int) -> str:
    left = (width,) * len(DESKS)
    if not 0 <= rank < ways(left):
        raise ValueError("no such order")
    out = ""
    while sum(left):
        for i, rest, offset in reversed(_branches(left)):
            if rank >= offset:
                rank -= offset
                out += DESKS[i]
                left = rest
                break
    return out


@lru_cache(maxsize=8)
def outcomes(board: Board) -> dict[Stock, int]:
    """Collect every order yielding each final stock, merging equivalent prefixes."""
    n = board.width

    @cache
    def visit(left: tuple[int, ...], stock: Stock) -> dict[Stock, int]:
        if not sum(left):
            return {stock: 1}
        groups: dict[Stock, int] = {}
        for i, rest, offset in _branches(left):
            after = board.move(stock, i * n + n - left[i])
            for key, mask in visit(rest, after).items():
                groups[key] = groups.get(key, 0) | (mask << offset)
        return groups

    out = visit((n,) * len(DESKS), board.opening)
    visit.cache_clear()
    return out


@cache
def respects(width: int, gate: Gate) -> int:
    """Find orders where the earlier row has already run, even if its move was skipped."""
    x, y = gate

    @cache
    def visit(left: tuple[int, ...]) -> int:
        if left[x // width] < width - x % width:
            return (1 << ways(left)) - 1
        if left[y // width] < width - y % width:
            return 0
        return sum(visit(rest) << offset for _, rest, offset in _branches(left))

    out = visit((width,) * len(DESKS))
    visit.cache_clear()
    return out


@cache
def subsets(count: int, limit: int) -> tuple[str, ...]:
    return tuple(
        "".join(group) for size in range(limit + 1) for group in combinations(ascii_lowercase[:count], size)
    )


@dataclass(frozen=True)
class Rules:
    all_orders: int
    by_gate: dict[str, int]

    @classmethod
    def compile(cls, width: int, gates: tuple[Gate, ...]) -> Rules:
        all_orders = (1 << ways((width,) * len(DESKS))) - 1
        return cls(all_orders, {ascii_lowercase[i]: respects(width, g) for i, g in enumerate(gates)})

    def allowed(self, keys: str) -> int:
        orders = self.all_orders
        for key in keys:
            orders &= self.by_gate[key]
        return orders


@dataclass(frozen=True)
class Check:
    orders: int
    failures: int

    @property
    def safe(self) -> bool:
        return self.orders > 0 and not self.failures

    def example(self, width: int) -> str | None:
        if not self.failures:
            return None
        first = self.failures & -self.failures
        return word(width, first.bit_length() - 1)


def check(job: Job, keys: str) -> Check:
    rules = Rules.compile(job.board.width, job.gates)
    if len(keys) > job.limit or len(set(keys)) != len(keys) or not set(keys) <= rules.by_gate.keys():
        raise ValueError("unknown, repeated or excess gate")
    orders = rules.allowed(keys)
    return Check(orders.bit_count(), orders & ~outcomes(job.board).get(job.target, 0))
