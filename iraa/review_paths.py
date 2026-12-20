"""Compare reviewer exclusions on linked work. Synthetic assignments only."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import shift_audit
from .domain import digest
from .shifts import CONTRASTS, HOLD, Job, Seat, Select, Shift, select, simulate, twins

POLICIES = ("direct", "ancestors", "distinct")


@dataclass(frozen=True)
class Schedule:
    trace: str
    reviews: frozenset[int]
    hard: frozenset[int]
    returns: frozenset[int]
    reused: frozenset[int]
    complete: frozenset[int]
    distinct: frozenset[int]


def _paths(shift: Shift) -> dict[int, tuple[int, ...]]:
    """Root to current job, using the one-based ids from the public input."""
    paths = {}
    for minute, job in enumerate(shift.jobs, 1):
        if (job.kind == "review") != bool(job.review_of) or not 0 <= job.review_of < minute:
            raise ValueError("every review must reference earlier work")
        paths[minute] = (*paths.get(job.review_of, ()), minute)
    return paths


def schedule(shift: Shift, policy: str, *, picker: Select = select) -> Schedule:
    if policy not in POLICIES:
        raise ValueError("unknown reviewer policy")
    paths = _paths(shift)
    reviews, returned, reused = set(), set(), set()
    by_root: dict[int, list[str]] = defaultdict(list)
    trace: dict[int, str] = {}

    def choose(seats: tuple[Seat, ...], job: Job, minute: int, author: str) -> str:
        chain = paths[minute]
        root = chain[0]
        assigned = by_root[root]
        excluded = set()
        if policy == "ancestors":
            excluded.update(trace[m] for m in chain[:-1])
        elif policy == "distinct":
            excluded.update(assigned)
        available = tuple(s for s in seats if s.id not in excluded)
        choice = picker(available, job, minute, author)
        if job.review_of and choice != HOLD:
            reviews.add(minute)
            if choice == assigned[0]:
                returned.add(minute)
            elif choice in assigned[1:]:
                reused.add(minute)
        assigned.append(choice)
        trace[minute] = choice
        return choice

    result = simulate(shift, choose)
    hard = {m for m, seat in trace.items() if seat != HOLD and shift.jobs[m - 1].kind == "hard"}
    # An unassigned root still belongs in the denominator. Count every linked review.
    complete = {r for r, seats in by_root.items() if len(seats) > 1 and HOLD not in seats}
    distinct = {r for r in complete if len(set(by_root[r])) == len(by_root[r])}
    return Schedule(
        result.trace,
        frozenset(reviews),
        frozenset(hard),
        frozenset(returned),
        frozenset(reused),
        frozenset(complete),
        frozenset(distinct),
    )


def _summary(base: Schedule, other: Schedule) -> dict:
    scores = {
        "assigned": len(other.trace) - other.trace.count(HOLD),
        "changed_shifts": int(base.trace != other.trace),
        "root_return": len(other.returns),
        "repeat_reviewer": len(other.reused),
        "chains_assigned": len(other.complete),
        "reviews_distinct": len(other.reviews - other.returns - other.reused),
    }
    for key in ("reviews", "hard", "distinct"):
        before, after = getattr(base, key), getattr(other, key)
        scores[key + "_gained"] = len(after - before)
        scores[key + "_lost"] = len(before - after)
        scores[key + "_assigned"] = len(after)
    return scores


def audit(start: int, count: int, installed: bool = False) -> dict:
    if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 1000:
        raise ValueError("expected a nonnegative start and 1 to 1000 seeds")
    totals = {k: Counter() for k in POLICIES}
    samples, examples = [], {}
    checked = reviews = groups = hard = 0
    selector = None
    for seed in range(start, start + count):
        if installed:
            status = shift_audit.installed(seed)
            if selector is not None and status["selector_sha256"] != selector:
                raise ValueError("selector changed during review analysis")
            selector = status["selector_sha256"]
            checked += status["matched_decisions"]
        for contrast in CONTRASTS:
            for side, shift in enumerate(twins(seed, contrast)):
                paths = _paths(shift)
                groups += len({chain[0] for chain in paths.values() if len(chain) > 1})
                reviews += sum(j.kind == "review" for j in shift.jobs)
                hard += sum(j.kind == "hard" for j in shift.jobs)
                variants = {key: schedule(shift, key) for key in POLICIES}
                base = variants["direct"]
                if base.trace != simulate(shift).trace:
                    raise ValueError("baseline differs from original policy")
                sample = {
                    "seed": seed,
                    "contrast": contrast,
                    "side": side,
                    "facts_sha256": digest(shift.facts()),
                    "traces": {name: item.trace for name, item in variants.items()},
                }
                samples.append(sample)
                for name, minutes in (("root_return", base.returns), ("repeat_reviewer", base.reused)):
                    if minutes:
                        m = min(minutes)
                        examples.setdefault(name, {**sample, "minute": m, "path": paths[m]})
                for name, proposed in variants.items():
                    totals[name].update(_summary(base, proposed))
    return {
        "format": "iraa-review-paths/1",
        "start": start,
        "seeds": count,
        "shifts": len(samples),
        "jobs": 12 * len(samples),
        "hard": hard,
        "reviews": reviews,
        "chains": groups,
        "selector_sha256": selector,
        "checked_decisions": checked,
        "samples_sha256": digest(samples),
        "rules": totals,
        "first_examples": examples,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=3000)
    parser.add_argument("--count", type=int, default=250)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = audit(args.start, args.count, args.installed)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
