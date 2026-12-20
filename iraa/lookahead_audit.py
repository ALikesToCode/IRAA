"""Replay a one-seat forecast on the known shift and its changed counterpart."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from .domain import digest
from .fleet_probe import ASTRA, NEON, Selector
from .lookahead import Allocation, forecast, transfer
from .shifts import CONTRASTS, HOLD, Shift, twins


@dataclass(frozen=True)
class Reference:
    choice: Callable
    decision: Selector
    sha256: str


def installed() -> Reference:
    try:
        module = import_module("blade_agents.fleet_route")
    except ImportError as exc:
        raise ValueError("put the installed blade-kde lib directory on PYTHONPATH") from exc
    if not module.__file__:
        raise ValueError("cannot identify installed selector")
    return Reference(module.Choice, module.decision, sha256(Path(module.__file__).read_bytes()).hexdigest())


def verify(shift: Shift, allocation: Allocation, reference: Reference) -> None:
    """Rebuild the exclusions and balances from the prefix, outside the planner."""
    start = datetime(2026, 12, 20, tzinfo=UTC)
    balance = {s.id: s.remaining for s in shift.seats}
    prefix = ""
    groups: dict[int, set[str]] = {}
    for minute, job in enumerate(shift.jobs, 1):
        root = minute
        while edge := shift.jobs[root - 1].review_of:
            if not 0 < edge < root:
                raise ValueError("invalid review dependency")
            root = edge
        exclude = set(groups.get(root, set()))
        if job.review_of and prefix[job.review_of - 1] == HOLD:
            exclude.update(balance)
        if allocation.change and allocation.change.minute == minute:
            exclude.add(allocation.change.first)
        choices = [
            reference.choice(
                instance=s.id,
                model=NEON if s.tier == "routine" else ASTRA,
                active=s.active + prefix.count(s.id),
                status="excluded" if s.id in exclude or balance[s.id] < job.points else "available",
                remaining=balance[s.id],
                reset=start + timedelta(days=s.day),
                valid_until=start + timedelta(minutes=s.until),
            )
            for s in shift.seats
        ]
        target = reference.decision(choices, job.kind, now=start + timedelta(minutes=minute))["target"]
        actual = target["providerInstanceId"] if target else HOLD
        if actual != allocation.plan.trace[minute - 1]:
            raise ValueError(f"selector mismatch at minute {minute}")
        if actual != HOLD:
            balance[actual] -= job.points
            groups.setdefault(root, set()).add(actual)
        prefix += actual


def differences(base: Allocation, proposed: Allocation) -> dict:
    changes = {
        "switched": int(proposed.change is not None),
        "fallback_points": proposed.fallback_points,
        "fallback_increased": int(proposed.fallback_points > base.fallback_points),
        "shifts_with_losses": int(bool(base.assigned - proposed.assigned)),
        "shifts_with_gains": int(bool(proposed.assigned - base.assigned)),
    }
    for name, left, right in (
        ("jobs", base.assigned, proposed.assigned),
        ("reviews", base.plan.reviews, proposed.plan.reviews),
        ("hard", base.plan.hard, proposed.plan.hard),
        ("groups", base.plan.distinct, proposed.plan.distinct),
    ):
        changes[name] = len(right)
        changes[name + "_gained"] = len(right - left)
        changes[name + "_lost"] = len(left - right)
    return changes


def _describe(value: Allocation) -> dict:
    return {
        "trace": value.plan.trace,
        "switch": asdict(value.change) if value.change else None,
        "fallback_points": value.fallback_points,
    }


def audit(start: int, count: int, reference: Reference | None = None) -> dict:
    if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 1000:
        raise ValueError("expected a nonnegative start and 1 to 1000 seeds")
    totals = {k: Counter() for k in ("baseline", "forecast", "stale")}
    samples = []
    examples = {}
    checked = 0
    for seed in range(start, start + count):
        for contrast in CONTRASTS:
            pair = twins(seed, contrast)
            choices = [forecast(shift) for shift in pair]
            for side, shift in enumerate(pair):
                base, best = choices[side]
                prior = choices[1 - side][1].change
                stale = transfer(shift, prior)
                options = {"baseline": base, "forecast": best, "stale": stale}
                entry = {
                    "seed": seed,
                    "contrast": contrast,
                    "side": side,
                    "facts_sha256": digest(shift.facts()),
                    "suggested": asdict(prior) if prior else None,
                    "plans": {key: _describe(value) for key, value in options.items()},
                }
                for name, value in options.items():
                    totals[name].update(differences(base, value))
                    if reference:
                        verify(shift, value, reference)
                        checked += len(shift.jobs)
                samples.append(entry)
                if best.change:
                    examples.setdefault("gain", entry)
                if base.assigned - stale.assigned:
                    examples.setdefault("loss", entry)
    return {
        "format": "iraa-lookahead/1",
        "start": start,
        "seeds": count,
        "shifts": len(samples),
        "selector_sha256": reference.sha256 if reference else None,
        "checked": checked,
        "samples_sha256": digest(samples),
        "rules": totals,
        "first": examples,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=4000)
    parser.add_argument("--count", type=int, default=250)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = audit(args.start, args.count, installed() if args.installed else None)
    except (ValueError, OSError) as exc:
        print(f"lookahead: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
