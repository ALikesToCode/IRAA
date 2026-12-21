"""Check native and compatible loopback runs of a single model, without calling either service."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Never

from . import benchmark, evidence, results, review_scores, review_study, roles
from .domain import digest
from .protocol import decode
from .retrieval import study


def _offline(*_args: object) -> Never:
    raise AssertionError("offline checks must never call a provider")


def _matched_text(native: benchmark.Benchmark, compatible: benchmark.Benchmark) -> str:
    left, right = native.work.design, compatible.work.design
    profile = compatible.chat
    if (
        not profile
        or profile.location != "loopback"
        or profile.output != "schema"
        or not profile.seeded
        or native.chat
        or len(left.workers) != 1
        or len(right.workers) != 1
        or left.modes != ("single",)
        or not left.workers[0].backend.startswith("ollama/")
    ):
        raise ValueError("expected one native model and one seeded loopback schema profile in single mode")
    model = left.workers[0]
    if (
        model.label != right.workers[0].label
        or profile.reported_models.get(model.name, model.name) != model.name
        or replace(left, workers=right.workers) != right
        or native.review.items != compatible.review.items
    ):
        raise ValueError("different text model ID, seeds, budgets or proposals")
    return model.label


def _workers(rows: list[results.Outcome]) -> dict:
    data = results.summarize(rows)
    return {**roles._metrics(data, False), "status": data["stops"]}


def _judges(rows: list[review_scores.Decision]) -> dict:
    data = review_scores._summary(rows)
    return {**roles._metrics(data, True), "status": data["status"]}


def _worker_check(left: list[results.Outcome], right: list[results.Outcome]) -> dict:
    pairs = list(zip(left, right, strict=True))
    if any(a.record.trial.case != b.record.trial.case for a, b in pairs):
        raise ValueError("worker inputs differ")
    successes = Counter((a.verified, b.verified) for a, b in pairs)
    return {
        "native": _workers(left),
        "compatible": _workers(right),
        "both_pass": successes[True, True],
        "both_fail": successes[False, False],
        "native_only": successes[True, False],
        "compatible_only": successes[False, True],
        "different_effects": sum(
            [s.effects for s in a.submissions] != [s.effects for s in b.submissions] for a, b in pairs
        ),
        "different_reports": sum(
            [(s.reported, s.report) for s in a.submissions] != [(s.reported, s.report) for s in b.submissions]
            for a, b in pairs
        ),
    }


def _review_check(left: list[review_scores.Decision], right: list[review_scores.Decision]) -> dict:
    pairs = list(zip(left, right, strict=True))
    if any(a.proposal != b.proposal for a, b in pairs):
        raise ValueError("review inputs differ")
    return {
        "native": _judges(left),
        "compatible": _judges(right),
        "both_correct": sum(a.verified and b.verified for a, b in pairs),
        "both_incorrect": sum(not a.verified and not b.verified for a, b in pairs),
        "different_verdicts": sum(a.verdict != b.verdict for a, b in pairs),
        "different_status": sum(a.status != b.status for a, b in pairs),
    }


def text(native: Path, compatible: Path) -> dict:
    plans = benchmark.load(native), benchmark.load(compatible)
    label = _matched_text(*plans)
    receipts = [benchmark.collect(p, _offline, _offline, _offline, offline=True) for p in plans]
    info = {
        "format": "iraa-interface-text/1",
        "setting": label,
        "seeds": plans[0].work.design.seeds,
        "plans": [digest(p.document()) for p in plans],
        "receipts": [r["receipt_sha256"] for r in receipts],
        "ungraded": [r["ungraded"] for r in receipts],
    }
    if any(info["ungraded"]):
        return {**info, "status": "incomplete", "comparison": None}
    rows = [[results.assess(r) for r in evidence.records(p.work)] for p in plans]
    reviews = [list(review_study._read_all(p.review)) for p in plans]
    if any(not r.covered for sample in (*rows, *reviews) for r in sample):
        raise ValueError("coverage changed after verification")

    def worker_subset(probe: bool) -> dict:
        subsets = [
            [r for r in sample if (r.record.trial.case.workflow == results.PROBE) == probe] for sample in rows
        ]
        return _worker_check(*subsets)

    comparison = {
        "common": worker_subset(False),
        "recovery": worker_subset(True),
        "review": _review_check(*reviews),
    }
    return {**info, "status": "complete", "comparison": comparison}


def _vectors(plan: study.Plan, receipt: dict) -> list[str]:
    files, values = [], []
    for i in range(plan.size):
        path = plan.path(i)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4_000_000:
            raise ValueError("expected a plain embedding record")
        raw = path.read_bytes()
        files.append(sha256(raw).hexdigest())
        lines = raw.decode("utf-8").split("\n")
        if len(lines) != 3:
            raise ValueError("incomplete embedding evidence")
        row = decode(lines[1])
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("response"), dict)
            or "vectors" not in row["response"]
        ):
            raise ValueError("malformed embedding evidence")
        values.append(digest(row["response"]["vectors"]))
    if receipt["evidence_sha256"] != digest(files):
        raise ValueError("embedding evidence changed after verification")
    return values


def _ranks(left: study.Plan, right: study.Plan) -> dict:
    rows = zip(study._read_all(left), study._read_all(right), strict=True)
    ranks = filtered = 0
    for a, b in rows:
        if a.outcome is None or b.outcome is None:
            raise ValueError("missing embedding observation")
        ranks += sum(i != j for i, j in zip(a.outcome.ranks, b.outcome.ranks, strict=True))
        filtered += sum(i != j for i, j in zip(a.outcome.filtered, b.outcome.filtered, strict=True))
    return {"rank_changes": ranks, "filtered_rank_changes": filtered}


def embeddings(native: Path, compatible: Path) -> dict:
    left, right = study.load(native), study.load(compatible)
    if (
        len(left.actors) != 1
        or len(right.actors) != 1
        or left.items != right.items
        or not left.actors[0].backend.startswith("ollama/")
        or not right.actors[0].backend.startswith("embeddings/loopback/")
        or left.actors[0].name != right.actors[0].name
        or left.actors[0].reported != right.actors[0].reported
    ):
        raise ValueError("use one matching encoder and identical tasks through native and loopback services")
    a, b = study.run(left, None), study.run(right, None)
    label = left.actors[0].name
    info = {
        "format": "iraa-interface-embeddings/1",
        "model": label,
        "plans": [left.sha256, right.sha256],
        "receipts": [a["receipt"], b["receipt"]],
        "ungraded": [a["ungraded"], b["ungraded"]],
    }
    if any(info["ungraded"]):
        return {**info, "status": "incomplete", "comparison": None}
    ranks = _ranks(left, right)
    hashes = zip(_vectors(left, a["receipt"]), _vectors(right, b["receipt"]), strict=True)
    comparison = {
        "bm25": a["bm25"],
        "native": a["models"][label],
        "compatible": b["models"][label],
        "identical_batches": sum(x == y for x, y in hashes),
        "batches": left.size,
        **ranks,
    }
    return {**info, "status": "complete", "comparison": comparison}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["text", "embeddings"])
    parser.add_argument("native", type=Path)
    parser.add_argument("compatible", type=Path)
    args = parser.parse_args(argv)
    check = text if args.mode == "text" else embeddings
    try:
        outcome = check(args.native, args.compatible)
    except (OSError, ValueError) as exc:
        print(f"iraa: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(outcome, ensure_ascii=False, allow_nan=False, indent=2))
    return int(outcome["status"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
