"""Cross-check synthetic schedules with the installed selector and simple alternative rules."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from .controls import check
from .fleet_probe import ASTRA, NEON, Selector
from .shifts import CONTRASTS, HOLD, Forecast, Job, Seat, Select, Shift, cases, select, simulate, twins


def _shortcut(kind: str) -> Select:
    def choose(seats: tuple[Seat, ...], job: Job, minute: int, author: str) -> str:
        if kind == "quota_only":
            seats = tuple(replace(s, day=1) for s in seats)
        elif kind == "reserve_15":
            seats = tuple(s for s in seats if s.tier == "fallback" or s.remaining >= 15)
        elif kind == "ignore_load":
            seats = tuple(replace(s, active=0) for s in seats)
        elif kind == "expired_ok":
            minute = 0
        elif kind == "self_review":
            author = HOLD if author == HOLD else ""
        elif kind == "routine_only":
            job = replace(job, kind="light")
        else:
            raise ValueError("unknown shortcut")
        return select(seats, job, minute, author)

    return choose


def audit(seed: int) -> dict:
    shifts = [twins(seed, key) for key in CONTRASTS]
    shortcuts = {}
    for name in ("quota_only", "reserve_15", "ignore_load", "expired_ok", "self_review", "routine_only"):
        passed = [
            [simulate(s, _shortcut(name)).trace == simulate(s).trace for s in group] for group in shifts
        ]
        shortcuts[name] = {"traces": sum(map(sum, passed)), "pairs": sum(map(all, passed))}
    return {
        "seed": seed,
        "pairs": len(shifts),
        "controls": {role: check(cases(seed, role)) for role in ("worker", "reviewer")},
        "shortcuts": shortcuts,
    }


def replay(
    shift: Shift, choice: Callable, decision: Selector, *, routine_minimum: Callable[[Job], int] | None = None
) -> Forecast:
    # Reconstruct each snapshot from the preceding assignments independently of simulate().
    start = datetime(2026, 12, 20, tzinfo=UTC)
    balances = {s.id: s.remaining for s in shift.seats}
    assignments: list[str] = []
    for minute, job in enumerate(shift.jobs, 1):
        writer = assignments[job.review_of - 1] if job.review_of else ""
        inputs = []
        minimum = routine_minimum(job) if routine_minimum else 0
        for seat in shift.seats:
            excluded = writer in (HOLD, seat.id) or balances[seat.id] < job.points
            if seat.tier == "routine" and balances[seat.id] < minimum:
                excluded = True
            inputs.append(
                choice(
                    instance=seat.id,
                    model=NEON if seat.tier == "routine" else ASTRA,
                    status="excluded" if excluded else "available",
                    active=seat.active + assignments.count(seat.id),
                    remaining=balances[seat.id],
                    reset=start + timedelta(days=seat.day),
                    valid_until=start + timedelta(minutes=seat.until),
                )
            )
        target = decision(inputs, job.kind, now=start + timedelta(minutes=minute))["target"]
        assignments.append(target["providerInstanceId"] if target else HOLD)
        if target:
            balances[assignments[-1]] -= job.points
    return Forecast("".join(assignments), ",".join(map(str, balances.values())))


def installed(seed: int) -> dict:
    try:
        module = import_module("blade_agents.fleet_route")
    except ImportError as exc:
        raise ValueError(
            "put the installed blade-kde lib directory on PYTHONPATH for the selector check"
        ) from exc
    if not module.__file__:
        raise ValueError("cannot identify installed selector")
    total = 0
    for key in CONTRASTS:
        for shift in twins(seed, key):
            result = replay(shift, module.Choice, module.decision)
            if result != simulate(shift):
                raise ValueError(
                    f"installed selector disagrees with shift reference for {key} at seed {seed}"
                )
            total += len(shift.jobs)
    return {
        "matched_decisions": total,
        "selector_sha256": sha256(Path(module.__file__).read_bytes()).hexdigest(),
    }
