"""Check how many mailing rules can be ruled out by the register's rank."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from fractions import Fraction
from math import lcm
from pathlib import Path

from ..domain import encode
from ..packet_evidence import checked_report
from .amendment_check import _choose, anchors, requires_two_changes, search
from .amendments import FULL, SHORT, SIZES, amendment
from .audit import _bits, _filters, replay
from .cases import response
from .desk import Job, Plan, grade


@dataclass(frozen=True)
class Span:
    rank: int
    # One equation per non-pivot column. Each term holds a bit and its coefficient.
    equations: tuple[tuple[tuple[int, int], ...], ...]

    def contains(self, mask: int) -> bool:
        return all(sum(c for bit, c in terms if bit & mask) == 0 for terms in self.equations)


def span(rows: list[int]) -> Span:
    """Reduce a square incidence table over the rationals. Keep exact integer tests."""
    n = len(rows)
    if any(type(r) is not int or not 0 <= r < 1 << n for r in rows):
        raise ValueError("expected a square binary register")
    table = [[Fraction((r >> j) & 1) for j in range(n)] for r in rows]
    pivots = []
    for column in range(n):
        k = len(pivots)
        i = next((i for i in range(k, n) if table[i][column]), None)
        if i is None:
            continue
        source = table[i]
        base = [value / source[column] for value in source]
        table[i], table[k] = table[k], base
        for r, row in enumerate(table):
            if r != k and row[column]:
                table[r] = [a - row[column] * b for a, b in zip(row, base, strict=True)]
        pivots.append(column)
    equations = []
    for j in range(n):
        if j in pivots:
            continue
        scale = lcm(*(row[j].denominator for row in table))
        terms = [(1 << j, -scale)]
        terms.extend((1 << p, int(scale * table[i][j])) for i, p in enumerate(pivots) if table[i][j])
        equations.append(tuple(terms))
    return Span(len(pivots), tuple(equations))


@dataclass(frozen=True)
class Check:
    rank: int
    candidates: int
    choices: int
    filters: Plan | None


def screen(job: Job, *, limit: int = SHORT, use_anchors: bool = True) -> Check:
    """Keep the original order and choice budget. Optionally omit the anchor filter."""
    if type(limit) is not int or limit < 0:
        raise ValueError("expected a nonnegative choice limit")
    fixed = anchors(job) if use_anchors else ()
    if use_anchors and not requires_two_changes(job, fixed):
        raise ValueError("expected a certified amendment")
    n = len(job.schools)
    cells = job.permitted()
    rows = [sum(1 << j for j, p in enumerate(job.programs) if (s, p) in cells) for s in job.schools]
    columns = [sum(1 << i for i, row in enumerate(rows) if row & (1 << j)) for j in range(n)]
    programs, schools = span(rows), span(columns)
    if programs.rank != schools.rank:
        raise AssertionError("row and column ranks disagree")
    # A k-slot dispatch is a sum of k outer products. Only when the rank
    # reaches the slot limit must both lists of indicator vectors be bases.
    if programs.rank != job.slots:
        return Check(programs.rank, 0, 0, None)
    marks = sum(1 << i for i in fixed)
    needed = sum(row << (i * n) for i, row in enumerate(rows))
    candidates = {}
    allowed_schools = {}
    allowed_programs = {}
    for x, y in _filters(rows):
        if x not in allowed_schools:
            allowed_schools[x] = schools.contains(x)
        if y not in allowed_programs:
            allowed_programs[y] = programs.contains(y)
        if allowed_schools[x] and allowed_programs[y]:
            group = sum(y << (i * n) for i in _bits(x))
            if not use_anchors or group & marks:
                candidates[group] = (x, y)
    groups = sorted(candidates, key=lambda g: (-g.bit_count(), g))
    picks, steps = _choose(groups, needed, limit)
    # Without anchors the first disjoint partition may exceed the slot limit.
    # Count that as a miss. Do not add a second search procedure to this control.
    if picks is None or len(picks) != job.slots:
        return Check(programs.rank, len(groups), steps, None)
    plan = []
    for choice in picks:
        a, b = candidates[groups[choice]]
        plan.append(("".join(job.schools[i] for i in _bits(a)), "".join(job.programs[i] for i in _bits(b))))
    return Check(programs.rank, len(groups), steps, tuple(plan))


def _sample(job: Job, use_anchors: bool) -> dict:
    before = search(job, anchors(job), FULL)
    if before.filters is None or before.choices <= SHORT:
        raise ValueError("expected a register passing the original difficulty screen")
    result = screen(job, use_anchors=use_anchors)
    if result.filters is not None and (
        not grade(job, response(result.filters))["verified"]
        or replay(job.document(), result.filters) != (0, 0, 0)
    ):
        raise AssertionError("rank control produced an invalid delivery")
    return {
        "rank": result.rank,
        "before": before.candidates,
        "after": result.candidates if result.rank == job.slots else None,
        "original_choices": before.choices,
        "choices": result.choices,
        "passed": result.filters is not None,
    }


def audit(starts: tuple[int, ...], count: int, *, use_anchors: bool = True) -> dict:
    if len(starts) != len(SIZES) or any(type(v) is not int for v in starts):
        raise ValueError("expected one integer start per size")
    if type(count) is not int or not 1 <= count <= 256:
        raise ValueError("expected 1 to 256 pairs per size")
    if len({i for s in starts for i in range(s, s + count)}) != len(starts) * count:
        raise ValueError("expected disjoint seed ranges")
    rows = []
    for i, (slots, size) in enumerate(SIZES):
        for seed in range(starts[i], starts[i] + count):
            job = amendment(seed, i)
            sides = [_sample(side, use_anchors) for side in job.jobs]
            rows.append(
                {
                    "size": size,
                    "slots": slots,
                    "seed": seed,
                    "sides": sides,
                    "passed": all(s["passed"] for s in sides),
                }
            )
    return {
        "format": "iraa-mail-rank/1" if use_anchors else "iraa-mail-rank-without-anchors/1",
        "limit": SHORT,
        "pairs": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "samples": rows,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, nargs=3, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--without-anchors", action="store_true")
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        result = audit(tuple(args.start), args.count, use_anchors=not args.without_anchors)
        print(encode(checked_report(args.check, result) if args.check else result))
    except (TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
