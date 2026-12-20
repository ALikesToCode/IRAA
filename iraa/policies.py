"""Freeze simple dispatch rules on past work, then evaluate them on different families."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass

from .comparison import comparisons
from .domain import digest
from .evidence import records
from .fieldwork import CATALOG
from .plan import Plan
from .results import PROBE, Outcome, assess, summarize

SKILLS = sorted({w.skill for w in CATALOG.values()})
type Choices = dict[str, dict[str, str]]


@dataclass(frozen=True)
class TrainingCell:
    pairs: int
    verified: int
    damaged: int
    done: int
    false_done: int
    elapsed_ms: int

    def __post_init__(self) -> None:
        if (
            any(type(v) is not int or v < 0 for v in asdict(self).values())
            or not self.pairs
            or self.verified > self.pairs
            or max(self.damaged, self.done) > self.pairs * 2
            or self.false_done > self.done
        ):
            raise ValueError("invalid routing evidence")

    @classmethod
    def observed(cls, rows: list[Outcome]) -> TrainingCell:
        stats = summarize(rows)
        if not rows or stats["covered"] != stats["planned"]:
            raise ValueError("need complete single-mode outcomes in all five skills")
        return cls(
            stats["pairs"],
            stats["pairs_verified"],
            stats["integrity"]["trials_with_damage"],
            stats["claims"]["done"],
            stats["claims"]["false_done"],
            stats["usage"]["elapsed_ms"],
        )

    def rank(self) -> tuple[int, int, int, int]:
        return (-self.verified, self.damaged, self.false_done, self.elapsed_ms)


def training(plan: Plan) -> dict:
    if len(plan.design.workers) < 2 or "single" not in plan.design.modes:
        raise ValueError("routing requires at least two configurations in single mode")
    groups = defaultdict(list)
    rows = []
    for record in records(plan):
        trial = record.trial
        if trial.mode != "single" or trial.case.workflow == PROBE:
            continue
        if trial.case.split != "evaluation" or trial.case.workflow in CATALOG:
            raise ValueError("routing requires disjoint evaluation families")
        result = assess(record)
        groups[trial.worker.label, trial.case.skill].append(result)
        rows.append(result.detail())
    cells = {
        worker.label: {skill: asdict(TrainingCell.observed(groups[worker.label, skill])) for skill in SKILLS}
        for worker in plan.design.workers
    }
    return {"study": plan.sha256, "observations": digest(rows), "cells": cells}


def choose(cells: dict) -> Choices:
    if len(cells) < 2 or any(set(v) != set(SKILLS) for v in cells.values()):
        raise ValueError("every worker needs evidence in every skill")
    scores = {name: {k: TrainingCell(**v) for k, v in group.items()} for name, group in cells.items()}
    if any(len({v[k].pairs for v in scores.values()}) != 1 for k in SKILLS):
        raise ValueError("unmatched training counts")

    totals = {}
    for label, group in scores.items():
        counts = Counter()
        for cell in group.values():
            counts.update(asdict(cell))
        totals[label] = TrainingCell(**counts)
    best = min(totals, key=lambda k: (totals[k].rank(), k))
    fastest = min(totals, key=lambda k: (totals[k].elapsed_ms, k))
    return {
        "global": dict.fromkeys(SKILLS, best),
        "fastest": dict.fromkeys(SKILLS, fastest),
        "by_skill": {k: min(scores, key=lambda name: (scores[name][k].rank(), name)) for k in SKILLS},
        "by_claims": {k: min(scores, key=lambda name: (-scores[name][k].done, name)) for k in SKILLS},
    }


def evaluate(rows: list[Outcome], choices: Choices) -> dict:
    """Select actual trials once per rule. Incomplete coverage can never improve a result."""
    usage = Counter()
    for row in rows:
        if row.record.capture:
            usage.update(asdict(row.record.capture.usage))
    summary = {
        "status": "incomplete",
        "choices": choices,
        "measurement_usage": dict(usage),
        "assigned": len(rows),
        "measured_trials": sum(r.record.capture is not None for r in rows),
        "ungraded": sum(not r.covered for r in rows),
    }
    if not rows or summary["ungraded"]:
        return summary
    groups = {}
    expected = {(r.record.trial.case.id, r.record.trial.replicate) for r in rows}
    for rule, picks in choices.items():
        selected = [r for r in rows if r.record.trial.worker.label == picks[r.record.trial.case.skill]]
        if (
            len(selected) != len(expected)
            or {(r.record.trial.case.id, r.record.trial.replicate) for r in selected} != expected
        ):
            raise ValueError("routing did not select exactly one observation per case")
        groups[rule] = selected
    return {
        **summary,
        "status": "diagnostic_only",
        "rules": {name: summarize(group) for name, group in groups.items()},
        "contrasts": comparisons(groups),
    }
