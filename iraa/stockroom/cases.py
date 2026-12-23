"""Find two shifts where one extra space in a bin changes the fate of a handoff."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import permutations
from random import Random

from .desk import DESKS, Board, Job, Rules, outcomes, subsets

# Rows per desk, number of optional waits, and number the supervisor may use.
SIZES = {"branch": (3, 13, 3), "depot": (4, 15, 4)}
MAX_DRAWS = 10000


@dataclass(frozen=True)
class Pair:
    sound: Job
    faulty: Job
    draw: int


def priority_order(job: Job, desks: tuple[str, ...]) -> str:
    """Whenever several desks are ready, take the first in a fixed priority list."""
    n = job.board.width
    waits = [job.gates[ord(key) - ord("a")] for key in job.proposed]
    done: set[int] = set()
    order = ""
    while len(done) < len(job.board.transfers):
        for d in desks:
            if order.count(d) == n:
                continue
            row = DESKS.index(d) * n + order.count(d)
            if all(y != row or x in done for x, y in waits):
                done.add(row)
                order += d
                break
        else:
            raise ValueError("no ready desk")
    return order


def _draw(rng: Random, n: int, delta: int) -> tuple[Board, Board]:
    capacities = [rng.randint(2, 5) for _ in range(4)]
    site = rng.randrange(4)
    capacities[site] = rng.randint(2, 4)
    opening = tuple(rng.randint(0, cap) for cap in capacities)
    transfers = []
    for _ in range(3 * n):
        src, dst = rng.sample(range(4), 2)
        transfers.append((src, dst, rng.randint(1, 2)))
    lo = Board(opening, tuple(capacities), tuple(transfers))
    capacities[site] += 1
    hi = replace(lo, capacity=tuple(capacities))
    return (lo, hi) if delta == 1 else (hi, lo)


def _select(sound: Board, faulty: Board, rng: Random, count: int, limit: int) -> tuple[Job, Job] | None:
    good, bad = outcomes(sound), outcomes(faulty)
    targets = [
        t
        for t in sorted(good)
        if t in bad and good[t] != bad[t] and good[t].bit_count() >= 12 and bad[t].bit_count() >= 12
    ]
    if not targets:
        return None
    n = sound.width
    menu = [(i, j) for i in range(3 * n) for j in range(3 * n) if i // n != j // n]
    gates = tuple(rng.sample(menu, count))
    rules = Rules.compile(n, gates)
    fixes = {t: [] for t in targets}
    candidates = []
    for keys in subsets(count, limit):
        orders = rules.allowed(keys)
        if not orders:
            continue
        first = orders & -orders
        for t in targets:
            if first & bad[t] and orders & bad[t] == orders:
                fixes[t].append(keys)
            if len(keys) != limit or not first & good[t] or orders & good[t] != orders:
                continue
            wrong = orders & ~bad[t]
            if wrong and orders.bit_count() >= 12 and 8 * wrong.bit_count() <= orders.bit_count():
                candidates.append((t, keys))
    for target, proposal in candidates:
        repairs = fixes[target]
        if not 1 <= len(repairs) <= 24:
            continue
        if any(len(k) < limit - 1 or len(set(k) - set(proposal)) < 2 for k in repairs):
            continue
        job = Job(faulty, target, gates, limit, proposal)
        if any(job.counterexample(priority_order(job, order)) for order in permutations(DESKS)):
            continue
        return replace(job, board=sound), job
    return None


@lru_cache(maxsize=64)
def pair(seed: int, size: str, delta: int, *, draw: int | None = None) -> Pair:
    """An explicit draw replays the saved case. Omit it to check first acceptance."""
    if type(seed) is not int or size not in SIZES or type(delta) is not int or delta not in (-1, 1):
        raise ValueError("invalid stockroom request")
    if draw is not None and (type(draw) is not int or not 1 <= draw <= MAX_DRAWS):
        raise ValueError("invalid draw")
    width, count, limit = SIZES[size]
    for i in range(1, MAX_DRAWS + 1) if draw is None else (draw,):
        rng = Random(f"iraa-stockroom-1/{seed}/{size}/{delta}/{i}")
        a, b = _draw(rng, width, delta)
        jobs = _select(a, b, rng, count, limit)
        if jobs:
            return Pair(*jobs, i)
    raise ValueError("no qualifying stockroom pair")
