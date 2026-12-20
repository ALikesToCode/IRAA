"""Explain plan errors by applying the submitted decisions to the simulated ledger."""

from __future__ import annotations

from collections import Counter

from .shifts import HOLD, Job, Seat, Shift, select, simulate, witness


def _reasons(seats: tuple[Seat, ...], job: Job, minute: int, author: str, choice: str) -> list[str]:
    if choice == HOLD:
        return ["unnecessary_hold"]
    seat = next(s for s in seats if s.id == choice)
    errors = {
        "held_source": author == HOLD,
        "self_review": author == choice,
        "expired": minute >= seat.until,
        "insufficient_points": seat.remaining < job.points,
        "wrong_tier": job.kind == "hard" and seat.tier != "fallback",
    }
    violations = [name for name, failed in errors.items() if failed]
    if violations:
        return violations
    return ["premature_fallback" if seat.tier == "fallback" else "ordering"]


def inspect(shift: Shift, trace: str, balances: str | None) -> dict:
    if len(trace) != len(shift.jobs) or not set(trace) <= {s.id for s in shift.seats} | {HOLD}:
        return {"status": "invalid_trace"}
    deviations = []

    def replay(seats: tuple[Seat, ...], job: Job, minute: int, author: str) -> str:
        submitted = trace[minute - 1]
        preferred = select(seats, job, minute, author)
        if submitted != preferred:
            deviations.append(
                {
                    "minute": minute,
                    "submitted": submitted,
                    "expected_given_prefix": preferred,
                    "reasons": _reasons(seats, job, minute, author, submitted),
                }
            )
        # An illegal choice still consumes points in this accounting check.
        # Never silently turn it into a hold or a correction.
        return submitted

    expected = simulate(shift)
    product = simulate(shift, replay)
    return {
        "status": "replayed",
        "first_correction": witness(trace, expected.trace),
        "reference_differences": sum(a != b for a, b in zip(trace, expected.trace, strict=True)),
        "deviations": deviations,
        "replayed": product.balances,
        "consistent": balances == product.balances if balances is not None else None,
        "reference_balances": balances == expected.balances,
    }


def summary(items: list[dict]) -> dict:
    deviations = [entry for item in items for entry in item.get("deviations", ())]
    conflicts = [item for item in items if item.get("consistent") is False]
    return {
        "assigned": len(items),
        "statuses": dict(Counter(item["status"] for item in items)),
        "deviations": len(deviations),
        "reasons": dict(Counter(reason for row in deviations for reason in row["reasons"])),
        "contradictions": len(conflicts),
        "matching_reference_but_inconsistent": sum(r["reference_balances"] for r in conflicts),
        "missing_balances": sum(r["status"] == "replayed" and r["consistent"] is None for r in items),
        "items": items,
    }
