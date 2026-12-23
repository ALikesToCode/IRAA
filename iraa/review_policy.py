"""Replay the cost and consequences of asking the same reviewer a second time."""

from __future__ import annotations

from collections.abc import Callable

from . import review_scores
from .review_changes import LIMITS, _differences, _limit
from .review_scores import Decision

type Arm = dict[tuple[str, str, int, bool], Decision]


def _unresolved(row: Decision) -> bool:
    return row.verdict not in ("accept", "reject")


def _mistake(row: Decision) -> str | None:
    if _unresolved(row):
        return "unresolved"
    if row.verified:
        return None
    return "false_accept" if row.verdict == "accept" else "false_reject"


def _bill(calls: list[Decision]) -> dict:
    turns = [row.turn for row in calls if row.turn is not None]
    if len(turns) != len(calls):
        raise ValueError("unrecorded call in policy comparison")
    outputs = [turn.output for turn in turns if turn.output is not None]
    return {
        "calls": len(calls),
        "unmetered": len(calls) - len(outputs),
        "input_tokens": sum(o.input_tokens for o in outputs),
        "output_tokens": sum(o.output_tokens for o in outputs),
        "elapsed_ms": sum(t.elapsed_ms for t in turns),
    }


def _outcome(arm: Arm, calls: list[Decision]) -> dict:
    stats = review_scores._summary(list(arm.values()))
    return {
        "pairs_verified": stats["pairs_verified"],
        "verified": stats["verified"],
        "false_accept": stats["false_accept"],
        "false_reject": stats["false_reject"],
        "abstain": sum(row.verdict == "abstain" for row in arm.values()),
        "no_verdict": sum(row.verdict is None for row in arm.values()),
        "usage": _bill(calls),
    }


def _changes(reference: Arm, chosen: Arm) -> dict:
    before, after = (review_scores._pairs(list(arm.values())) for arm in (reference, chosen))
    new_errors = {
        f"new_{name}": sum(
            _mistake(row) == name and _mistake(reference[key]) != name for key, row in chosen.items()
        )
        for name in ("false_accept", "false_reject", "unresolved")
    }
    return {
        "pairs_gained": sum(after[k] and not before[k] for k in before),
        "pairs_lost": sum(before[k] and not after[k] for k in before),
        **new_errors,
    }


def _compare(short: Arm, long: Arm, baseline: dict, repeat: Callable[[Decision], bool]) -> dict:
    # Only the first verdict is visible when choosing to request the second call.
    extra = {key: long[key] for key, row in short.items() if repeat(row)}
    chosen = short | extra
    result = _outcome(chosen, [*short.values(), *extra.values()])
    delta = _changes(long, chosen)
    usage = result["usage"]
    saved = None
    if not baseline["unmetered"] and not usage["unmetered"]:
        saved = baseline["output_tokens"] - usage["output_tokens"]
    harm = any(delta[k] for k in ("pairs_lost", "new_false_accept", "new_false_reject", "new_unresolved"))
    return {
        **result,
        **delta,
        "extra_calls": len(extra),
        "output_saved": saved,
        "qualifies": saved is not None and saved > 0 and not harm,
    }


def replay(rows: list[Decision]) -> dict:
    if any(not row.covered for row in rows):
        raise ValueError("cannot compare policies with an ungraded call")
    if len({row.model for row in rows}) != 1:
        raise ValueError("expected one reviewer")
    # Use the same paired-input and coverage checks as the frozen study.
    _differences(rows)
    short, long = [
        {(*r.proposal.group, r.proposal.correct): r for r in rows if _limit(r) == cap} for cap in LIMITS
    ]
    reference = _outcome(long, list(long.values()))
    bill = reference["usage"]
    return {
        "pairs": len(long) // 2,
        "long": reference,
        "short": _compare(short, long, bill, lambda _: False),
        "repeat_unresolved": _compare(short, long, bill, _unresolved),
        "repeat_unless_rejected": _compare(short, long, bill, lambda r: r.verdict != "reject"),
    }
