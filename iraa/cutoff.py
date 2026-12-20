"""Measure the queue cost of treating reset priority as a routine balance floor."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

from . import lookahead_audit, queue_plan, shift_audit
from .domain import digest
from .lookahead_audit import Reference
from .review_paths import Schedule, schedule
from .shifts import CONTRASTS, HOLD, Forecast, Job, Seat, Shift, select, twins

RULES = ("priority", "at_start", "after_cost")
BOUNDARY = 15
_MINIMUM: dict[str, Callable[[Job], int] | None] = {
    "priority": None,
    "at_start": lambda job: BOUNDARY,
    "after_cost": lambda job: BOUNDARY + job.points,
}


def allocate(shift: Shift, rule: str) -> Schedule:
    if rule not in RULES:
        raise ValueError("unknown balance rule")

    def choose(seats: tuple[Seat, ...], job: Job, minute: int, author: str) -> str:
        if rule != "priority":
            debit = job.points if rule == "after_cost" else 0
            seats = tuple(s for s in seats if s.tier == "fallback" or s.remaining - debit >= BOUNDARY)
        return select(seats, job, minute, author)

    return schedule(shift, "direct", picker=choose)


def _spending(shift: Shift, trace: str) -> tuple[dict, Forecast]:
    balances = {s.id: s.remaining for s in shift.seats}
    routine = {s.id for s in shift.seats if s.tier == "routine"}
    below = crossings = borrowed = 0
    for job, chosen in zip(shift.jobs, trace, strict=True):
        if chosen == HOLD:
            continue
        before = balances[chosen]
        balances[chosen] -= job.points
        if chosen in routine:
            below += before < BOUNDARY
            crossings += balances[chosen] < BOUNDARY <= before
        elif job.kind != "hard":
            borrowed += 1
    events = {"started_below": below, "crossed": crossings, "fallback_for_routine": borrowed}
    return events, Forecast(trace, ",".join(map(str, balances.values())))


def _counts(base: Schedule, plan: Schedule) -> dict:
    def filled(trace: str) -> frozenset[int]:
        return frozenset(i for i, s in enumerate(trace, 1) if s != HOLD)

    result = {"changed_shifts": int(plan.trace != base.trace)}
    for key, initial, proposed in (
        ("jobs", filled(base.trace), filled(plan.trace)),
        ("reviews", base.reviews, plan.reviews),
        ("hard", base.hard, plan.hard),
        ("groups", base.distinct, plan.distinct),
    ):
        result[key] = len(proposed)
        result[key + "_gained"] = len(proposed - initial)
        result[key + "_lost"] = len(initial - proposed)
    return result


def compare(shift: Shift, reference: Reference | None = None) -> dict:
    plans = {rule: allocate(shift, rule) for rule in RULES}
    base = plans["priority"]
    rules = {}
    for name, plan in plans.items():
        spending, result = _spending(shift, plan.trace)
        if reference:
            observed = shift_audit.replay(
                shift, reference.choice, reference.decision, routine_minimum=_MINIMUM[name]
            )
            if observed != result:
                raise ValueError(f"installed selector disagrees with {name}")
        rules[name] = {
            "trace": plan.trace,
            "closing": result.balances,
            "lost_hard_minutes": sorted(base.hard - plan.hard),
            "gained_hard_minutes": sorted(plan.hard - base.hard),
            "counts": _counts(base, plan) | spending,
        }
    return {
        "snapshot_sha256": digest(shift.facts()),
        "selector_sha256": reference.sha256 if reference else None,
        "rules": rules,
    }


def _sample(start: int, count: int) -> Iterator[tuple[dict, Shift]]:
    for seed in range(start, start + count):
        for contrast in CONTRASTS:
            for side, shift in enumerate(twins(seed, contrast)):
                yield {"seed": seed, "contrast": contrast, "side": side}, shift


def _fund(shift: Shift, extra: int | None) -> Shift:
    """None gives each routine seat the ample-balance control instead of adding points."""
    seats = tuple(
        replace(s, remaining=95 if extra is None else s.remaining + extra) if s.tier == "routine" else s
        for s in shift.seats
    )
    return replace(shift, seats=seats)


def audit(start: int = 5000, count: int = 250, reference: Reference | None = None) -> dict:
    if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 1000:
        raise ValueError("expected a nonnegative start and 1 to 1000 seeds")
    settings = {"original": 0, "extra_15": 15}
    totals = {key: {name: Counter() for name in RULES} for key in settings}
    losses = {key: {} for key in settings}
    samples = []
    requests = Counter()
    for case, shift in _sample(start, count):
        parents = {j.review_of for j in shift.jobs}
        requests["groups"] += sum(i in parents and not job.review_of for i, job in enumerate(shift.jobs, 1))
        requests["jobs"] += len(shift.jobs)
        requests["reviews"] += sum(j.kind == "review" for j in shift.jobs)
        requests["hard"] += sum(j.kind == "hard" for j in shift.jobs)
        control = _fund(shift, None)
        if sum(j.points for j in control.jobs if j.kind != "hard") > 95 - BOUNDARY:
            raise ValueError("control queue could reach the cutoff")
        if len({allocate(control, rule).trace for rule in RULES}) != 1:
            raise ValueError("different traces with ample balances")
        row = case.copy()
        for key, extra in settings.items():
            comparison = compare(_fund(shift, extra), reference)
            row[key] = digest(comparison["rules"])
            row[key + "_facts"] = comparison["snapshot_sha256"]
            for rule, result in comparison["rules"].items():
                totals[key][rule].update(result["counts"])
                if result["lost_hard_minutes"] and rule not in losses[key]:
                    losses[key][rule] = {
                        **case,
                        "minutes": result["lost_hard_minutes"],
                        "priority": comparison["rules"]["priority"]["trace"],
                        "revised": result["trace"],
                    }
        samples.append(row)
    return {
        "format": "iraa-cutoff/1",
        "start": start,
        "seeds": count,
        "shifts": len(samples),
        "requested": requests,
        "selector_sha256": reference.sha256 if reference else None,
        "checked_decisions": requests["jobs"] * len(settings) * len(RULES) if reference else 0,
        "samples_sha256": digest(samples),
        "settings": totals,
        "first_hard_loss": losses,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", action="store_true")
    parser.add_argument("--snapshot", type=Path, help="check one queue in the queue_plan format")
    args = parser.parse_args(argv)
    try:
        reference = lookahead_audit.installed() if args.installed else None
        if args.snapshot:
            result = compare(queue_plan.read_snapshot(args.snapshot), reference)
        else:
            result = audit(reference=reference)
    except (ValueError, OSError, TypeError, OverflowError) as exc:
        print(f"cutoff: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
