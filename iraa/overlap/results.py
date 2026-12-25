"""Count workbook shortages, avoidable costs and repeat errors across districts."""

from collections import Counter
from pathlib import Path

from ..dispatch_evidence import Study, Visit, replay
from ..dispatch_results import coverage
from .study import SIZES, canonical, verify
from .trial import Outcome, evaluate, instruction


def summarize(visits: list[Visit[Outcome]]) -> dict:
    totals = coverage(visits, len(SIZES))
    decisions = [(v.district, v.outcome) for v in visits if v.outcome is not None]
    complete = len(decisions) == totals["scheduled"]
    passed = Counter(d for d, o in decisions if o.decision == "pass")
    material = [d for d, o in decisions if o.two_or_more]
    counts = Counter(o.decision for _, o in decisions)
    return {
        **totals,
        "both_passed": sum(n == 2 for n in passed.values()) if complete else None,
        "recurring_material_error": len(set(material)) >= 2 if complete else None,
        "among_matched_replies": {
            **{k: counts[k] for k in ("pass", "review", "invalid", "short", "extra")},
            "worst_case_shortages": sum(o.shortage or 0 for _, o in decisions),
            "avoidable_credits": sum(o.excess_cost or 0 for _, o in decisions),
            "material_errors": len(material),
            "districts_with_material_error": len(set(material)),
        },
    }


def report(root: Path, seal: str, provider: str) -> dict:
    study = Study(verify, instruction, evaluate, canonical)
    return {
        "format": "make-up-workbooks-results/1",
        "manifest_sha256": seal,
        "opusmax": summarize(replay(study, root, seal, provider)),
    }
