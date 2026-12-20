"""Reconcile local usage with each sealed response, including repeated requests."""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from . import (
    benchmark,
    collection,
    deck_study,
    evidence,
    fallback_study,
    grant,
    handoff_study,
    permit_study,
    review_budgets,
    review_holds,
    review_study,
    seat_study,
)
from .checklist_study import Plan as ChecklistPlan
from .checklist_study import records as checklist_records
from .collection import Study
from .grant_budget import Budget
from .protocol import Model, decode
from .transport import Turn

type Charge = tuple[str, str, int, int]
type Request = tuple[str, str]


def _plans(root: Path) -> Iterator[Study]:
    _, spec = collection.read(root)
    if isinstance(spec, benchmark.Benchmark):
        yield spec.work
        yield spec.review
    else:
        yield spec


def _charges(spec: Study) -> Iterator[tuple[Model, Turn]]:
    if isinstance(spec, deck_study.Plan):
        for i, (status, turn) in enumerate(deck_study.records(spec)):
            if status == "withheld":
                continue
            if turn is None:
                raise ValueError("unsealed grant packet")
            yield spec.request(i).actor, turn
        return
    if isinstance(spec, review_study.Plan):
        records: Iterator[review_study.Decision]
        marker = spec.root / review_holds.MARKER
        if isinstance(spec, fallback_study.Plan):
            records = (row for row in fallback_study.records(spec) if row.status != "withheld")
        elif isinstance(spec, seat_study.Plan):
            records = (row for row in seat_study.records(spec) if row.status != "withheld")
        elif isinstance(spec, handoff_study.Plan):
            records = (row for row in handoff_study.records(spec) if row.status != "withheld")
        elif isinstance(spec, permit_study.Plan):
            records = permit_study.records(spec)
        elif isinstance(spec, ChecklistPlan):
            records = (row for row in checklist_records(spec) if row.status != "withheld")
        elif isinstance(spec, review_budgets.Plan) and (marker.exists() or marker.is_symlink()):
            review_holds.verify(spec)
            rows, holds = review_holds.classify(spec)
            records = (row for row in rows if row.index not in holds)
        elif isinstance(spec, review_budgets.Plan):
            records = review_budgets.records(spec)
        else:
            records = review_study._read_all(spec)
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


def _count(spec: Study, charges: Counter[Charge], errors_seen: Counter[Request]) -> dict:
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
            errors_seen[turn.request_sha256, actor.effort] += 1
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
    no_output: Counter[Request] = Counter()
    studies = {}
    for root in folders:
        for spec in _plans(root):
            if spec.sha256 in studies:
                raise ValueError("duplicate grant study")
            studies[spec.sha256] = _count(spec, seen, no_output)

    uri = budget.path.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        charged = Counter(
            db.execute(
                """SELECT request_sha256, effort, input_tokens, output_tokens
               FROM calls WHERE status='measured'"""
            )
        )
        held = Counter(db.execute("SELECT request_sha256, effort FROM calls WHERE status!='measured'"))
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
        "matched_without_usage": (held & no_output).total(),
        "holds_without_evidence": (held - no_output).total(),
        "no_output_without_hold": (no_output - held).total(),
        "maximum_accounted_tokens": start["measured"] + start["held"],
        "balanced": balanced,
    }
