"""Pause a collection between sealed assignments, never inside a model call."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from time import monotonic

from . import evidence, plan, review_budgets, review_study

Progress = Callable[[int, int, str], None]


def validate(limit: int | None, seconds: int | None, *, collecting: bool) -> None:
    for value in (limit, seconds):
        if value is not None and (not collecting or type(value) is not int or value < 1):
            raise ValueError("a positive batch limit applies only to collection")


def status(spec: plan.Plan | review_study.Plan) -> dict:
    if isinstance(spec, review_budgets.Plan):
        counts = Counter(r.status for r in review_budgets.records(spec))
    elif isinstance(spec, review_study.Plan):
        counts = Counter(r.status for r in review_study._read_all(spec))
    else:
        counts = Counter(r.status for r in evidence.records(spec))
    return {
        "plan_sha256": spec.sha256,
        "planned": counts.total(),
        "coverage": dict(counts),
        "remaining": counts["missing"],
    }


class _Paused(Exception):
    """The latest record is closed and the plan has more work."""

    def __init__(self, state: dict) -> None:
        self.state = state


def run(
    collect: Callable[[Progress], dict],
    progress: Progress,
    snapshot: Callable[[], dict],
    *,
    limit: int | None,
    seconds: int | None,
) -> dict:
    validate(limit, seconds, collecting=True)
    if seconds is None and limit is None:
        return collect(progress)

    start = monotonic()
    new = 0

    def record(index: int, total: int, outcome: str) -> None:
        nonlocal new
        new += 1
        progress(index, total, outcome)
        # Let the collector's retention and error handling run on outages.
        if outcome == "provider_error":
            return
        if new == limit or (seconds is not None and monotonic() - start >= seconds):
            # Earlier sessions may already have filled the end of the schedule.
            state = snapshot()
            if state["remaining"]:
                raise _Paused(state)

    try:
        return collect(record)
    except _Paused as pause:
        return {**pause.state, "status": "paused", "new_assignments": new}
