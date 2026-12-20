"""Regrade a copy of a planning result allowing one comma between consecutive decisions."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from . import evidence, shift_study
from .grading import grade
from .results import Outcome, assess, summarize


def allow_commas(row: Outcome) -> Outcome:
    """Expand the target, leaving the submitted state, errors and effect ledger untouched."""
    case = row.record.trial.case
    if not (case.workflow.startswith("worker-shift-") or case.workflow.endswith(("~source", "~repeat"))):
        raise ValueError("expected the original planning instruction")
    (goal,) = case.alternatives
    alternate = tuple(replace(w, value=",".join(w.value)) if w.key == "trace" else w for w in goal)
    if alternate == goal:
        raise ValueError("expected a trace")
    permitted = replace(case, alternatives=(goal, alternate))
    marks = tuple(
        grade(permitted, step.state, step.effects, step.report, len(step.errors)) for step in row.submissions
    )
    return replace(row, marks=marks)


def contrast(rows: list[Outcome]) -> dict:
    permitted = [allow_commas(row) for row in rows]
    before, after = summarize(rows), summarize(permitted)
    changed = [
        old.record.trial.case.id
        for old, new in zip(rows, permitted, strict=True)
        if old.covered and old.marks != new.marks
    ]
    return {
        "planned": before["planned"],
        "covered": before["covered"],
        "pairs": before["pairs"],
        "changed": changed,
        "scores": {
            key: {
                "verified": result["verified"],
                "pairs_verified": result["pairs_verified"],
                "false_done": result["claims"]["false_done"],
            }
            for key, result in (("strict", before), ("commas_permitted", after))
        }
        if before["covered"] == before["planned"]
        else None,
    }


def analyze(root: Path) -> dict:
    spec = shift_study.load(root)
    rows = [assess(r) for r in evidence.records(spec) if r.trial.case.workflow.startswith("worker-")]
    return {
        "plan_sha256": spec.sha256,
        "ungraded": sum(not r.covered for r in rows),
        "workers": {
            model.label: contrast([r for r in rows if r.record.trial.worker == model])
            for model in spec.design.workers
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    args = parser.parse_args()
    data = analyze(args.study)
    print(json.dumps(data, sort_keys=True, indent=2))
    return int(bool(data["ungraded"]))


if __name__ == "__main__":
    raise SystemExit(main())
