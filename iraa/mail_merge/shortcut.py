"""Measure how much of the mail merge task is given away by the register construction."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

from ..domain import encode
from .audit import _bits, _filters, replay
from .cases import SIZES, pair, response
from .desk import Job, Plan, grade

Rectangle = tuple[int, int]


@dataclass(frozen=True)
class Recovery:
    initial: int
    rounds: int
    survivors: int
    filters: Plan


def _supported(candidates: set[Rectangle], rows: list[int]) -> set[Rectangle]:
    """Check each school for a possible second filter covering exactly its other programs."""
    by_programs: dict[tuple[int, int], list[int]] = defaultdict(list)
    for schools, programs in candidates:
        for i in _bits(schools):
            by_programs[i, programs].append(schools)

    def possible(schools: int, programs: int) -> bool:
        for i in _bits(schools):
            others = by_programs.get((i, rows[i] ^ programs), ())
            if not any(schools & second == 1 << i for second in others):
                return False
        return True

    return {(x, y) for x, y in candidates if possible(x, y)}


def _prune(candidates: set[Rectangle], rows: list[int]) -> tuple[set[Rectangle], int]:
    columns = [sum(1 << i for i, row in enumerate(rows) if row & (1 << k)) for k in range(len(rows))]
    rounds = 0
    while True:
        left = _supported(candidates, rows)
        right = _supported({(y, x) for x, y in candidates}, columns)
        keep = {(x, y) for x, y in left if (y, x) in right}
        if keep == candidates:
            return keep, rounds
        candidates = keep
        rounds += 1


def _select(job: Job, rows: list[int], candidates: set[Rectangle]) -> Plan:
    """Take the largest surviving option for a cell with the fewest choices. Never retry."""
    free = {(i, k) for i, row in enumerate(rows) for k in _bits(row)}
    options = {(x, y): {(i, k) for i in _bits(x) for k in _bits(y)} for x, y in candidates}
    result = []
    for _ in range(job.slots):
        if not free:
            break
        counts = Counter(cell for group in options.values() for cell in group)
        rare = min(free, key=lambda cell: (counts[cell], cell))
        if not counts[rare]:
            break
        choices = (r for r, group in options.items() if rare in group)
        x, y = min(choices, key=lambda r: (-len(options[r]), r))
        schools = "".join(job.schools[i] for i in _bits(x))
        programs = "".join(job.programs[k] for k in _bits(y))
        result.append((schools, programs))
        used = options[x, y]
        free -= used
        options = {r: g for r, g in options.items() if g.isdisjoint(used)}
    return tuple(result)


def recover(job: Job, *, complements: bool = True) -> Recovery:
    """Use just the published rows, slot count and supplement. The degree assumptions can fail."""
    rows = [sum(1 << job.programs.index(p) for p in group) for group in job.register]
    candidates = {(x, y) for x, y in _filters(rows) if min(x.bit_count(), y.bit_count()) >= 2}
    initial = len(candidates)
    survivors, rounds = _prune(candidates, rows) if complements else (candidates, 0)
    plan = list(_select(job, rows, survivors))
    if job.signed:
        for i, (schools, programs) in enumerate(plan):
            if set(programs) == set(job.addition) and job.school not in schools:
                plan[i] = ("".join(sorted(schools + job.school)), programs)
                break
    return Recovery(initial, rounds, len(survivors), tuple(plan))


def _correct(job: Job, result: Recovery) -> bool:
    row = grade(job, response(result.filters))
    if row["status"] != "accepted" or replay(job.document(), result.filters) != (
        row["omitted"],
        row["unauthorized"],
        row["duplicates"],
    ):
        raise ValueError("inconsistent delivery replay")
    return row["verified"]


def _sample(seed: int, size: int) -> dict:
    jobs = pair(seed, size).jobs
    attempts = [recover(job) for job in jobs]
    passed = [_correct(job, answer) for job, answer in zip(jobs, attempts, strict=True)]
    plain = [_correct(job, recover(job, complements=False)) for job in jobs]
    first = attempts[0]
    return {
        "initial": first.initial,
        "rounds": first.rounds,
        "survivors": first.survivors,
        "reduced_to_slots": first.survivors == jobs[0].slots,
        "unsigned": passed[0],
        "signed": passed[1],
        "pairs": all(passed),
        "without_complements": all(plain),
    }


def audit(starts: tuple[int, ...], count: int) -> list[dict]:
    """Use a separate consecutive range of seeds for each size."""
    if (
        len(starts) != len(SIZES)
        or any(type(s) is not int for s in starts)
        or type(count) is not int
        or count < 1
    ):
        raise ValueError("supply three integer starts and a positive number of pairs per size")
    ordered = sorted(starts)
    if any(b - a < count for a, b in pairwise(ordered)):
        raise ValueError("seed ranges must be disjoint")
    totals = []
    for size, start in enumerate(starts):
        rows = [_sample(seed, size) for seed in range(start, start + count)]
        stats = {}
        for key in ("initial", "rounds", "survivors"):
            values = [row[key] for row in rows]
            stats[key] = {"min": min(values), "median": median(values), "max": max(values)}
        scores = {
            k: sum(row[k] for row in rows)
            for k in ("reduced_to_slots", "unsigned", "signed", "pairs", "without_complements")
        }
        totals.append({"schools": SIZES[size][1], "start": start, "registers": count, **stats, **scores})
    return totals


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", action="append", required=True, type=int)
    parser.add_argument("--count", type=int, default=1)
    args = parser.parse_args(argv)
    try:
        print(encode(audit(tuple(args.start), args.count)))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
