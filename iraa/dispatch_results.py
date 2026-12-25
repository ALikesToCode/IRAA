"""Count dispatch decisions by district. Report the time and token observations separately."""

from __future__ import annotations

from collections import Counter

from .dispatch_evidence import Decision, Visit


def _total(values: list[int | None]) -> dict:
    measured = [x for x in values if x is not None]
    return {
        "observed": len(measured),
        "missing": len(values) - len(measured),
        "sum": sum(measured) if measured else None,
    }


def coverage[Result](visits: list[Visit[Result]], district_count: int) -> dict:
    districts = Counter(v.district for v in visits)
    if any(d not in range(1, district_count + 1) or n > 2 for d, n in districts.items()):
        raise ValueError("expected at most two visits per district")
    planned = 2 * district_count
    return {
        "scheduled": planned,
        "started": len(visits),
        "unstarted": planned - len(visits),
        "interrupted": sum(not v.returned for v in visits),
        "returned": sum(v.returned for v in visits),
        "late_replies": sum(v.returned and not v.timely for v in visits),
        "other_unmatched_replies": sum(v.returned and v.timely and v.outcome is None for v in visits),
        "matched_replies": sum(v.outcome is not None for v in visits),
        "districts_scheduled": district_count,
        "all_started": {
            "elapsed_ms": _total([v.elapsed_ms for v in visits]),
            "output_tokens": _total([v.output_tokens for v in visits]),
            "document_displays": sum(v.displays for v in visits),
        },
    }


def summarize(visits: list[Visit[Decision]], district_count: int, repair: str) -> dict:
    totals = coverage(visits, district_count)
    matched = [(v.district, v.outcome) for v in visits if v.outcome is not None]
    complete = len(matched) == totals["scheduled"]
    passed = Counter(d for d, o in matched if o.decision == "pass")
    service = {d for d, o in matched if o.decision == "stopped"}
    rental = {d for d, o in matched if o.decision == "rental"}
    hard = [d for d, o in matched if o.one_edit_suffices is False]
    counts = Counter(o.decision for _, o in matched)
    return {
        **totals,
        "both_passed": sum(n == 2 for n in passed.values()) if complete else None,
        "recurring_consequential_error": len(service | rental) >= 2 if complete else None,
        "among_matched_replies": {
            **{k: counts[k] for k in ("pass", "invalid", "review", "stopped", "rental")},
            "blocked_combinations": sum(o.blocked or 0 for _, o in matched),
            "avoidable_credits": sum(o.avoidable_charge or 0 for _, o in matched),
            "districts_with_service_error": len(service),
            "districts_with_spending_error": len(rental),
            "districts_with_either": len(service | rental),
            f"orders_beyond_one_{repair}": len(hard),
            f"districts_beyond_one_{repair}": len(set(hard)),
        },
    }
