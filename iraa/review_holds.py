"""Collect distinct remaining proposals without resending observations that already failed."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from . import grant, review_budgets, review_changes, review_study, study
from .domain import digest
from .protocol import Model
from .review_scores import Decision
from .transport import Infer, ProviderError

MARKER = "review-holds.json"


def classify(spec: review_budgets.Plan) -> tuple[list[Decision], dict[int, int]]:
    """Only a prior sealed provider error on an identical observation can explain an absence."""
    failed: dict[str, int] = {}
    held: dict[int, int] = {}
    decisions = []
    for row in review_budgets.records(spec):
        key = digest(row.proposal.public)
        if row.status == "interrupted":
            raise ValueError("preserve interrupted review assignments")
        if key in failed:
            if row.status != "missing":
                raise ValueError("a later copy was already attempted")
            held[row.index] = failed[key]
            row = replace(row, status="withheld")
        elif row.status == "provider_error":
            failed[key] = row.index
        decisions.append(row)
    if not failed:
        raise ValueError("expected an existing provider error")
    return decisions, held


def _exports(spec: review_budgets.Plan) -> tuple[dict, dict[str, bytes]]:
    rows, held = classify(spec)
    if any(r.status == "missing" for r in rows):
        raise ValueError("unrelated missing reviews cannot be withheld")
    data = review_changes.report(rows)
    if not data["ungraded"] or data["changes"]:
        raise ValueError("incomplete coverage must suppress allowance comparisons")
    sources = [
        {
            "withheld": index,
            "earlier_failure": cause,
            "observation_sha256": digest(rows[index].proposal.public),
        }
        for index, cause in held.items()
    ]
    scores = study._json({"plan_sha256": spec.sha256, "holds": sources, **data})
    files = [(i, study._hash(spec.path(i))) for i in range(spec.size) if i not in held]
    receipt = {
        "format": "iraa-withheld-reviews/1",
        "plan_sha256": spec.sha256,
        "planned": spec.size,
        "ungraded": data["ungraded"],
        "coverage": data["coverage"],
        "attempted": len(files),
        "withheld": len(held),
        "decisions_sha256": digest(files),
        "holds_sha256": digest(sources),
        "results_sha256": sha256(scores).hexdigest(),
        "reader_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    return receipt, {"results.json": scores, MARKER: study._json(receipt)}


def verify(spec: review_budgets.Plan) -> dict:
    receipt, exports = _exports(spec)
    if (spec.root / "receipt.json").exists() or (spec.root / "receipt.json").is_symlink():
        raise ValueError("unexpected completion receipt for withheld reviews")
    for name, contents in exports.items():
        path = spec.root / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != contents:
            raise ValueError(f"changed or missing review export: {name}")
    return receipt


def collect(
    spec: review_budgets.Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
) -> dict:
    if any(
        (spec.root / f).exists() or (spec.root / f).is_symlink()
        for f in (MARKER, "results.json", "receipt.json")
    ):
        raise ValueError("existing export, verify offline")
    rows, _ = classify(spec)
    # Keep the original order and call limits. Never write a decision for a local hold.
    for row in rows:
        if row.status != "missing":
            continue
        actor, _ = spec.slot(row.index)
        if resolve(actor.label) != actor:
            raise ValueError("reviewer differs from the frozen plan")
        result = review_changes.assess(review_study._record(spec, row.index, infer))
        progress(row.index + 1, spec.size, result.status)
        if result.status == "provider_error":
            raise ProviderError("additional provider error retained, inspect before continuing")
    receipt, files = _exports(spec)
    study._publish(spec.root, files)
    return receipt


def _progress(done: int, planned: int, status: str) -> None:
    if done % 10 == 0 or done == planned or status != "finished":
        print(f"trial {done}/{planned} {status}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--verify", action="store_true")
    action.add_argument("--resume", action="store_true")
    parser.add_argument("--grant", action="store_true")
    args = parser.parse_args(argv)
    if args.resume != args.grant:
        parser.error("collection requires --resume and --grant together")
    try:
        spec = review_budgets.load(args.study)
        if args.verify:
            receipt = verify(spec)
        else:
            grant.preflight()
            receipt = collect(spec, grant.infer, grant.resolve, _progress)
    except (OSError, ValueError, ProviderError) as exc:
        print(f"review holds: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return int(bool(receipt["ungraded"]))


if __name__ == "__main__":
    raise SystemExit(main())
