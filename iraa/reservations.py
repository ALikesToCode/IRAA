"""Measure hard work delayed by letting routine jobs borrow a single fallback seat."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from . import shift_audit
from .domain import digest
from .shifts import CONTRASTS, HOLD, Job, Seat, Shift, select, simulate, twins

RULES = ("next", "queue", "exclusive", "upper_bound")


@dataclass(frozen=True)
class Allocation:
    trace: str
    hard: frozenset[int]
    routine: frozenset[int]
    borrowed: frozenset[int]

    @property
    def total(self) -> int:
        return len(self.hard) + len(self.routine)


def _allocation(shift: Shift, fallback: str, trace: str) -> Allocation:
    hard, ordinary, borrowed = set(), set(), set()
    for minute, (job, choice) in enumerate(zip(shift.jobs, trace, strict=True), 1):
        if choice == HOLD:
            continue
        if job.kind == "hard":
            hard.add(minute)
        else:
            ordinary.add(minute)
            if choice == fallback:
                borrowed.add(minute)
    return Allocation(trace, frozenset(hard), frozenset(ordinary), frozenset(borrowed))


def _reserve(shift: Shift, minute: int, seat: Seat, policy: str) -> int:
    """Points for the next hard job or all hard jobs still reachable in order."""
    if policy == "exclusive":
        return seat.remaining
    if policy not in ("next", "queue"):
        raise ValueError("unknown reservation rule")
    balance = seat.remaining
    for time, job in enumerate(shift.jobs[minute:], minute + 1):
        if time >= seat.until:
            break
        if job.kind != "hard":
            continue
        if job.points <= balance:
            balance -= job.points
        if policy == "next":
            break
    return seat.remaining - balance


def _run(shift: Shift, fallback: str, policy: str, held: frozenset[int] = frozenset()) -> Allocation:
    def choose(seats: tuple[Seat, ...], job: Job, minute: int, author: str) -> str:
        decision = select(seats, job, minute, author)
        if decision != fallback or job.kind == "hard":
            return decision
        if policy == "given":
            return HOLD if minute in held else fallback
        seat = next(s for s in seats if s.id == fallback)
        return HOLD if seat.remaining - job.points < _reserve(shift, minute, seat, policy) else fallback

    return _allocation(shift, fallback, simulate(shift, choose).trace)


def _alternatives(shift: Shift, fallback: str, held: frozenset[int]) -> Iterator[Allocation]:
    # A different valid path first diverges at a routine fallback choice. Branch there
    # and re-run all subsequent decisions, including reviews of now-held work.
    current = _run(shift, fallback, "given", held)
    yield current
    for minute in sorted(current.borrowed):
        if minute > max(held, default=0):
            yield from _alternatives(shift, fallback, held | {minute})


def compare(shift: Shift) -> dict[str, Allocation]:
    spares = [s.id for s in shift.seats if s.tier == "fallback"]
    if len(spares) != 1 or not 1 <= len(shift.jobs) <= 12:
        raise ValueError("expected one fallback and up to twelve jobs")
    (fallback,) = spares
    options = _alternatives(shift, fallback, frozenset())
    base = next(options)
    result = {"current": base}
    for rule in RULES[:-1]:
        result[rule] = _run(shift, fallback, rule)
    # This is a hindsight bound among legal accept-or-hold choices for routine overflow.
    result["upper_bound"] = max((base, *options), key=lambda p: (len(p.hard), p.total))
    return result


def _change(original: Allocation, revised: Allocation) -> dict[str, int]:
    gain = len(revised.hard) - len(original.hard)
    return {
        "hard_assigned": len(revised.hard),
        "routine_assigned": len(revised.routine),
        "assigned": revised.total,
        "borrowed": len(revised.borrowed),
        "hard_gained": len(revised.hard - original.hard),
        "hard_lost": len(original.hard - revised.hard),
        "routine_gained": len(revised.routine - original.routine),
        "routine_lost": len(original.routine - revised.routine),
        "shifts_changed": int(original.trace != revised.trace),
        "shifts_more_hard": int(gain > 0),
        "shifts_less_hard": int(gain < 0),
        "more_hard_no_lower_total": int(gain > 0 and revised.total >= original.total),
        "lower_total_no_more_hard": int(gain <= 0 and revised.total < original.total),
    }


def audit(start: int, count: int, installed: bool = False) -> dict:
    if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 1000:
        raise ValueError("expected a nonnegative start and 1 to 1000 seeds")
    scores = {name: Counter() for name in ("current", *RULES)}
    samples = []
    first = {}
    hard = checked = 0
    selector = None
    for seed in range(start, start + count):
        if installed:
            report = shift_audit.installed(seed)
            if selector is not None and selector != report["selector_sha256"]:
                raise ValueError("selector changed during audit")
            selector = report["selector_sha256"]
            checked += report["matched_decisions"]
        for key in CONTRASTS:
            for side, shift in enumerate(twins(seed, key)):
                outcomes = compare(shift)
                original = outcomes["current"]
                hard += sum(j.kind == "hard" for j in shift.jobs)
                sample = {
                    "seed": seed,
                    "contrast": key,
                    "side": side,
                    "facts_sha256": digest(shift.facts()),
                    "traces": {k: v.trace for k, v in outcomes.items()},
                }
                samples.append(sample)
                for policy, value in outcomes.items():
                    delta = _change(original, value)
                    scores[policy].update(delta)
                    if delta["shifts_more_hard"]:
                        first.setdefault(policy, sample)
    return {
        "format": "iraa-reservations/1",
        "start": start,
        "seeds": count,
        "shifts": len(samples),
        "jobs": 12 * len(samples),
        "hard": hard,
        "checked_decisions": checked,
        "selector_sha256": selector,
        "samples_sha256": digest(samples),
        "rules": scores,
        "first_gain": first,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=2000)
    parser.add_argument("--count", type=int, default=250)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = audit(args.start, args.count, args.installed)
    except (ValueError, OSError) as exc:
        print(f"reservations: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
