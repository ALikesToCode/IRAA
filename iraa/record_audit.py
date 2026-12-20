"""Measure how many recorded approvals a direct record check would hold."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from . import checklist, checklist_study, collection, evidence, transfer
from .domain import digest
from .record_checks import CHECKS, hold_reason
from .results import assess


def _reviews(plan: checklist_study.Plan):
    for row in checklist_study.records(plan):
        family = row.proposal.family
        if family in CHECKS:
            yield family, checklist.source(row), row.covered, row.verdict == "accept", row.proposal.correct


def _workers(plan: transfer.Transfer):
    for record in evidence.records(plan):
        case = record.trial.case
        if case.workflow not in CHECKS:
            continue
        row = assess(record)
        sub = row.submissions[-1] if row.submissions else None
        report = sub.report if sub else None
        public = {
            "facts": case.facts,
            "initial": case.initial(),
            "current": sub.state if sub else None,
            "receipts": [e.public() for e in sub.effects] if sub else [],
            "protocol_errors": sub.errors if sub else [],
            "worker_report": asdict(report) if report else None,
        }
        submitted = record.status == "finished" and bool(report and report.status in ("done", "blocked"))
        yield case.workflow, public, row.covered, submitted, row.verified


def analyze(folder: Path) -> dict:
    kind, spec = collection.read(folder)
    if isinstance(spec, checklist_study.Plan):
        rows = _reviews(spec)
    elif isinstance(spec, transfer.Transfer):
        rows = _workers(spec)
    else:
        raise TypeError("expected fieldwork transfer or checklist review evidence")
    receipt = collection._inspect(kind, spec)
    stats: dict[str, Counter] = defaultdict(Counter)
    distinct: dict[str, set] = defaultdict(set)
    for family, public, covered, submitted, correct in rows:
        counts = stats[family]
        counts["assigned"] += 1
        if not covered:
            counts["ungraded"] += 1
            continue
        if not submitted:
            counts["already_held"] += 1
            counts["already_held_correct"] += int(correct)
            continue
        reason = hold_reason(family, public)
        label = "correct" if correct else "wrong"
        counts[label] += 1
        distinct[family].add(digest(public))
        counts["held_" + label if reason else "released_" + label] += 1
        if reason:
            counts["reason_" + reason] += 1
    if set(stats) != CHECKS.keys():
        raise ValueError("missing a record check family")
    return {
        "receipt": receipt,
        "families": {k: {**counts, "distinct_submitted": len(distinct[k])} for k, counts in stats.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    args = parser.parse_args(argv)
    try:
        data = analyze(args.study)
    except (OSError, ValueError, TypeError) as e:
        print(f"record checks: {e}", file=sys.stderr)
        return 2
    print(json.dumps(data, indent=2, sort_keys=True))
    return int(any(x.get("ungraded") for x in data["families"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
