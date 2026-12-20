"""Estimate four routing rules by keeping entire workflow families out of model selection."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from .comparison import advice
from .policies import SKILLS, TrainingCell, choose
from .profiles import Sample, matched_samples
from .results import Outcome, summarize

_BUCKETS = ("ungraded", "budget", "damage", "protocol", "outcome", "report", "verified")


def category(row: Outcome) -> str:
    if not row.covered:
        return "ungraded"
    if row.record.status == "budget":
        return "budget"
    if row.verified:
        return "verified"
    final = row.marks[-1]
    if final.violations:
        return "damage"
    if not final.protocol_valid:
        return "protocol"
    return "report" if final.state_correct else "outcome"


def _failures(rows: Sample) -> dict:
    groups = defaultdict(list)
    for row in rows:
        groups[row.record.trial.case.workflow].append(row)
    counts = Counter(category(row) for row in rows)
    return {
        "all": {k: counts[k] for k in _BUCKETS},
        "workflows": {k: dict(Counter(category(r) for r in v)) for k, v in sorted(groups.items())},
    }


def _training(rows: Sample, held_out: str) -> dict:
    by_skill = defaultdict(list)
    for row in rows:
        case = row.record.trial.case
        if case.workflow != held_out:
            by_skill[case.skill].append(row)
    return {skill: asdict(TrainingCell.observed(by_skill[skill])) for skill in SKILLS}


def _evaluate(groups: dict[str, Sample], workflows: dict[str, str]) -> dict:
    selections = {}
    changes = 0
    scores = defaultdict(list)
    for workflow, skill in sorted(workflows.items()):
        training = {model: _training(rows, workflow) for model, rows in groups.items()}
        picks = {rule: chosen[skill] for rule, chosen in choose(training).items()}
        changes += int(picks["by_skill"] != picks["global"])
        credit = {}
        for rule, model in picks.items():
            sample = [row for row in groups[model] if row.record.trial.case.workflow == workflow]
            scores[rule].extend(sample)
            credit[rule] = summarize(sample)["pairs_verified"]
        selections[workflow] = {
            "skill": skill,
            "chosen": picks,
            "pairs_verified": credit,
            "change_from_global": credit["by_skill"] - credit["global"],
        }
    expected = len(next(iter(groups.values())))
    if any(len(rows) != expected for rows in scores.values()):
        raise ValueError("incomplete held-out selection")
    return {
        "selections": selections,
        "rules": {rule: summarize(rows) for rule, rows in scores.items()},
        "skill_changed_selection": changes,
    }


def backtest(folders: list[Path]) -> dict:
    groups, sources, repeats = matched_samples(folders)
    workflows = {r.record.trial.case.workflow: r.record.trial.case.skill for r in next(iter(groups.values()))}
    counts = Counter(workflows.values())
    reasons = []
    if len(groups) < 2:
        reasons.append("no_comparator")
    if any(counts[skill] < 2 for skill in SKILLS):
        reasons.append("need_two_workflows_per_skill")
    if not all(r.covered for rows in groups.values() for r in rows):
        reasons.append("incomplete_coverage")
    screens = {}
    for skill in sorted(counts):
        by_model = {
            key: [r for r in rows if r.record.trial.case.skill == skill] for key, rows in groups.items()
        }
        screens[skill] = advice(by_model)
    return {
        "format": "iraa-backtest/1",
        "status": "withheld" if reasons else "diagnostic_only",
        "reasons": reasons,
        "sources": sources,
        "repeats": repeats,
        "families": len(workflows),
        "settings": len(groups),
        "assigned_cases": sum(len(rows) for rows in groups.values()),
        "measured_cases": sum(r.record.capture is not None for rows in groups.values() for r in rows),
        "categories": {key: _failures(rows) for key, rows in sorted(groups.items())},
        "routing": screens,
        **(_evaluate(groups, workflows) if not reasons else {}),
    }
