"""Find the point at which learning the rest of the day's callers stops helping.

After h calls have been answered or put on hold, disclose the complete remaining
schedule. Decisions already made still stand. Grade the resulting plan under
the original rules with no disclosure.
"""

from __future__ import annotations

import argparse
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Literal, TypedDict

from ..domain import encode
from ..packet_evidence import checked_report
from .cases import SIZES, assignments
from .desk import District
from .solver import Dispatch, _Families, solve


class Outcome(TypedDict):
    saving: int
    guarantee: Literal["all", "some", "none"]
    sample: bool


class Record(TypedDict):
    seed: int
    size: str
    hold: bool
    steps: list[Outcome]


class _Notice(_Families):
    """Reuse the ordinary send and hold rules until disclosure."""

    def __init__(self, day: District, after: int):
        super().__init__(day)
        self.after = after
        self.match: dict[tuple[int, ...], int] = {(): self.all}
        self.known: dict[tuple[int, int | None], int] = {}

    def _assign(self, sequence: tuple[int, ...]) -> int:
        # The dispatcher knows this entire sequence before sending anyone.
        if sequence not in self.match:
            self.match[sequence] = self._any_teacher(self._assign(sequence[1:]), sequence[0])
        return self.match[sequence]

    def _disclose(self, seen: int, pending: int | None = None) -> int:
        key = (seen, pending)
        if key not in self.known:
            rest = [i for i in self.schools if not seen >> i & 1]
            left = self.district.calls - seen.bit_count()
            teams = self.all
            for tail in combinations(rest, left):
                callers = tail if pending is None else tuple(sorted((*tail, pending)))
                teams &= self._assign(callers)
            self.known[key] = teams
        return self.known[key]

    def _win(self, seen: int, hold: bool) -> int:
        if seen.bit_count() == self.after:
            return self._disclose(seen)
        return super()._win(seen, hold)

    def _hold(self, seen: int, waiting: int) -> int:
        if seen.bit_count() == self.after:
            return self._disclose(seen, waiting)
        return super()._hold(seen, waiting)


def with_notice(day: District, hold: bool, after: int) -> Dispatch:
    """Compute all feasible teams and openings when the suffix is announced."""
    if type(after) is not int or not 1 <= after <= day.calls:
        raise ValueError("announce after a call within the day")
    if type(hold) is not bool:
        raise ValueError("expected a hold rule")
    return _Notice(day, after).dispatch(hold)


def _verdict(day: District, temporary: Dispatch, actual: Dispatch) -> Outcome:
    if temporary.cost is None or actual.cost is None:
        raise ValueError("expected a winnable district")
    if actual.teams & ~temporary.teams or temporary.cost > actual.cost:
        raise AssertionError("knowing more ruled out a valid roster")
    if temporary.cost < actual.cost:
        return {"saving": actual.cost - temporary.cost, "guarantee": "none", "sample": False}

    # A tie on price alone cannot certify an instruction. Every combination of
    # sound first actions on a team is valid because the calls are alternatives.
    certain = True
    for team in temporary.cheapest:
        easy = temporary.options(team)
        real = actual.options(team)
        if any(set(row) - set(allowed) for row, allowed in zip(easy, real, strict=True)):
            certain = False
            break
    example = temporary.sample(day)
    correct = all(
        t in row for t, row in zip(example.first, actual.options(temporary.cheapest[0]), strict=True)
    )
    return {"saving": 0, "guarantee": "all" if certain else "some", "sample": correct}


def profile(day: District, hold: bool) -> list[Outcome]:
    """Each entry covers all optimal replies under that much advance notice."""
    actual = solve(day).policy(hold)
    output: list[Outcome] = []
    previous = solve(day).hindsight.teams
    for after in range(1, max(day.calls, 2)):
        rule = with_notice(day, hold, after)
        if rule.teams & ~previous:
            raise AssertionError("delaying the announcement helped")
        previous = rule.teams
        output.append(_verdict(day, rule, actual))
    if rule != actual:
        raise AssertionError("announcing only the last caller changed a decision")
    return output


def _summarize(rows: list[Record]) -> dict:
    lines = []
    for step in range(len(rows[0]["steps"])):
        outcomes: dict[int, list[Outcome]] = {}
        for row in rows:
            outcomes.setdefault(row["seed"], []).append(row["steps"][step])
        totals, pairs = Counter(), Counter()
        passed = 0
        for sides in outcomes.values():
            a, b = sides
            levels = {a["guarantee"], b["guarantee"]}
            totals.update([a["guarantee"], b["guarantee"]])
            category = "none" if "none" in levels else "some" if "some" in levels else "all"
            pairs[category] += 1
            passed += a["sample"] and b["sample"]
        lines.append(
            {
                "after": step + 1,
                "pairs_passed": passed,
                "by_reply": {k: totals[k] for k in ("none", "some", "all")},
                "by_pair": {k: pairs[k] for k in ("none", "some", "all")},
            }
        )
    return {"pairs": len(rows) // 2, "results": lines}


def report(start: int = 20101, groups: int = 8) -> dict:
    if type(start) is not int or type(groups) is not int or groups < 1:
        raise ValueError("supply a starting seed and a positive group count")
    rows: list[Record] = []
    for group in range(groups):
        base = start + 4 * group
        for task in assignments(tuple(range(base, base + 4))):
            rows.append(
                {
                    "seed": task.seed,
                    "size": task.size,
                    "hold": task.hold,
                    "steps": profile(task.day, task.hold),
                }
            )
    summary = {size: _summarize([r for r in rows if r["size"] == size]) for size in SIZES}
    return {
        "format": "iraa-reserve-notice/1",
        "start": start,
        "groups": groups,
        "rows": rows,
        "summary": summary,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=20101)
    parser.add_argument("--groups", type=int, default=8)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        value = report(args.start, args.groups)
        print(encode(checked_report(args.check, value) if args.check else value))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
