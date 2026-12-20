"""Reconcile local usage with each sealed response, including repeated requests."""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from . import (
    benchmark,
    budget_study,
    evidence,
    grant,
    review_budgets,
    review_study,
    shift_study,
    transfer,
    worksheets,
)
from .grant_budget import Budget
from .plan import Plan
from .protocol import Model, decode
from .transport import Turn

type Study = Plan | review_study.Plan
type Charge = tuple[str, str, int, int]


def _plans(root: Path) -> Iterator[Study]:
    loaders = {
        "plan.json": transfer.load,
        "transfer.json": transfer.load,
        "shifts.json": shift_study.load,
        "worksheets.json": worksheets.load,
        "budget.json": budget_study.load,
        "reviews.json": review_study.load,
        "review-budgets.json": review_budgets.load,
        "benchmark.json": benchmark.load,
    }
    markers = [root / name for name in loaders if (root / name).exists()]
    if root.is_symlink() or len(markers) != 1 or markers[0].is_symlink():
        raise ValueError("choose a plain study folder with exactly one manifest")
    spec = loaders[markers[0].name](root)
    if isinstance(spec, benchmark.Benchmark):
        yield spec.work
        yield spec.review
    else:
        yield spec


def _charges(spec: Study) -> Iterator[tuple[Model, Turn]]:
    if isinstance(spec, review_study.Plan):
        records = (
            review_budgets.records(spec)
            if isinstance(spec, review_budgets.Plan)
            else review_study._read_all(spec)
        )
        for decision in records:
            if decision.turn is None:
                raise ValueError("unsealed grant review")
            yield spec.slot(decision.index)[0], decision.turn
        return
    for row in evidence.records(spec):
        if row.capture is None:
            raise ValueError("unsealed grant trial")
        # Replay has checked the entire chain. Recount individual receipts, never the report totals.
        lines = spec.file(row.index).read_text(encoding="utf-8").split("\n")[1:-2]
        if len(lines) != row.capture.usage.calls:
            raise ValueError("grant trial changed after replay")
        for line in lines:
            item = decode(line)
            if not isinstance(item, dict) or "stage" not in item:
                raise ValueError("invalid grant turn")
            actor = row.trial.reviewer if item["stage"] == "review" else row.trial.worker
            if actor is None:
                raise ValueError("missing reviewer")
            yield actor, evidence._turn(item)


def _count(spec: Study, charges: Counter[Charge]) -> dict:
    calls = inputs = outputs = errors = 0
    checked = set()
    for actor, turn in _charges(spec):
        if actor not in checked:
            if grant.resolve(actor.label) != actor:
                raise ValueError("grant adapter or model differs from the study")
            checked.add(actor)
        calls += 1
        if turn.output is None:
            errors += 1
            continue
        answer = turn.output
        inputs += answer.input_tokens
        outputs += answer.output_tokens
        charges[(turn.request_sha256, actor.effort, answer.input_tokens, answer.output_tokens)] += 1
    return {"calls": calls, "without_output": errors, "input_tokens": inputs, "output_tokens": outputs}


def reconcile(budget: Budget, folders: list[Path]) -> dict:
    if not folders:
        raise ValueError("provide all grant studies")
    start = budget.status()
    seen: Counter[Charge] = Counter()
    studies = {}
    for root in folders:
        for spec in _plans(root):
            if spec.sha256 in studies:
                raise ValueError("duplicate grant study")
            studies[spec.sha256] = _count(spec, seen)

    uri = budget.path.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        charged = Counter(
            db.execute(
                """SELECT request_sha256, effort, input_tokens, output_tokens
               FROM calls WHERE status='measured'"""
            )
        )
    if start != budget.status():
        raise ValueError("ledger changed during audit")
    unmatched_usage = (charged - seen).total()
    unmatched_evidence = (seen - charged).total()
    missing = sum(row["without_output"] for row in studies.values())
    balanced = not (unmatched_usage or unmatched_evidence or missing or start["held"])
    return {
        "format": "iraa-grant-audit/1",
        "external_fee_usd": None,
        **start,
        "studies": studies,
        "matched_calls": (charged & seen).total(),
        "unmatched_usage": unmatched_usage,
        "unmatched_evidence": unmatched_evidence,
        "balanced": balanced,
    }
