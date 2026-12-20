"""Measure which errors two pre-execution checks could have stopped. Offline replay only."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from . import binding, context_screen, evidence, optima
from .dockets import VIEWS, locate, study
from .results import Outcome, assess


def _measure(rows: list[Outcome], size: int) -> dict:
    fields = ("allowed", "wrong", "damaging", "adjacent", "correct_lost")
    rules = {key: dict.fromkeys(fields, 0) for key in ("original", "record", "both")}
    for row in rows:
        if not row.submissions:
            continue
        submission = row.submissions[0]
        writes = [effect.write for effect in submission.effects]
        if not writes:
            continue
        case = row.record.trial.case
        family = case.workflow.split("~")[0]
        checks = binding.check(family, locate(case.facts), writes)
        mark = row.marks[0]
        damage = bool(mark.violations)
        valid = mark.state_correct and not damage and not mark.rejected
        adjacent = not row.verified and context_screen.explain(row, size) == "only_adjacent_file"
        for key, allow in zip(rules, (True, checks.record, checks.prerequisites), strict=True):
            values = rules[key]
            values["allowed"] += int(allow)
            values["wrong"] += int(allow and not valid)
            values["damaging"] += int(allow and damage)
            values["adjacent"] += int(allow and adjacent)
            values["correct_lost"] += int(not allow and valid)
    return {"without_proposal": len(rows) - rules["original"]["allowed"], "rules": rules}


def _witnesses(rows: list[Outcome]) -> list[dict]:
    """Explain feasible but suboptimal proposals without changing either policy."""
    items = []
    for row in rows:
        case = row.record.trial.case
        family = case.workflow.split("~")[0]
        if not row.submissions or family not in ("table", "setup-cost"):
            continue
        writes = [event.write for event in row.submissions[0].effects]
        record = locate(case.facts)
        if not binding.check(family, record, writes).prerequisites:
            continue
        choice = optima.compare(family, record, writes)
        if (choice["reason"] is None) != row.marks[0].state_correct:
            raise ValueError("independent optimization and graded state disagree")
        if choice["reason"]:
            items.append({"case": case.id, "worker": row.record.trial.worker.label, **choice})
    return items


def audit(root: Path) -> dict:
    spec = study.load(root)
    if not binding.RULES.keys() <= set(spec.design.workflows):
        raise ValueError("missing workflow for the record comparison")
    receipt = study._publish(spec, study.analyze(spec), offline=True)
    families = defaultdict(list)
    selected = []
    for index, task in enumerate(spec.design.schedule()):
        family, view = task.case.workflow.split("~")
        if family in binding.RULES and view in VIEWS[2:]:
            outcome = assess(evidence.replay(spec, index, task))
            families[family].append(outcome)
            selected.append(outcome)
    size = spec.design.size
    missing = sum(not row.covered for row in selected)
    return {
        "format": "iraa-record-binding/1",
        "source": receipt,
        "rows": size,
        "workers": [w.label for w in spec.design.workers],
        "seeds": spec.design.seeds,
        "assigned": len(selected),
        "ungraded": missing,
        "summary": None if missing else _measure(selected, size),
        "optimization_witnesses": None if missing else _witnesses(selected),
        "workflows": {} if missing else {k: _measure(v, size) for k, v in families.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args(argv)
    try:
        result = audit(args.journal)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        print(f"binding audit: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(bool(result["ungraded"]))


if __name__ == "__main__":
    raise SystemExit(main())
