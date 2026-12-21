"""Record or verify a set of study receipts offline, with gaps and controls kept separate."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Never

from . import (
    benchmark,
    bill_wording,
    budget_study,
    checklist_study,
    deck_study,
    fallback_study,
    form_study,
    handoff_study,
    interrupted,
    number_study,
    permit_study,
    plan,
    review_budgets,
    review_holds,
    review_study,
    seat_study,
    shift_study,
    study,
    transfer,
    worksheets,
)
from .dockets import study as journal
from .domain import digest, encode
from .protocol import decode
from .retrieval import study as retrieval_study

type Study = plan.Plan | review_study.Plan | deck_study.Plan
type Reader = tuple[Callable, Callable, Callable | None]
_READERS: dict[str, Reader] = {
    "plan.json": (plan.load, study.complete, study.analyze),
    "journal.json": (journal.load, journal.complete, journal.analyze),
    "transfer.json": (transfer.load, study.complete, study.analyze),
    "shifts.json": (shift_study.load, shift_study.complete, shift_study.analyze),
    "forms.json": (form_study.load, form_study.complete, form_study.analyze),
    "worksheets.json": (worksheets.load, worksheets.complete, worksheets.analyze),
    bill_wording.FILE: (bill_wording.load, bill_wording.complete, bill_wording.analyze),
    deck_study.FILE: (deck_study.load, deck_study.complete, None),
    number_study.FILE: (number_study.load, number_study.complete, None),
    seat_study.FILE: (seat_study.load, seat_study.complete, None),
    fallback_study.FILE: (fallback_study.load, fallback_study.complete, None),
    "budget.json": (budget_study.load, budget_study.complete, budget_study.analyze),
    "reviews.json": (review_study.load, review_study.complete, review_study.analyze),
    permit_study.FILE: (permit_study.load, permit_study.complete, permit_study.analyze),
    "review-budgets.json": (review_budgets.load, review_budgets.complete, review_budgets.analyze),
    "benchmark.json": (benchmark.load, benchmark.collect, None),
    "checklist.json": (checklist_study.load, checklist_study.complete, None),
    "handoff-review.json": (handoff_study.load, handoff_study.complete, None),
}


def _marker(root: Path) -> str:
    keys = (*_READERS, retrieval_study.FILE)
    markers = [key for key in keys if (root / key).exists() or (root / key).is_symlink()]
    if root.is_symlink() or len(markers) != 1 or (root / markers[0]).is_symlink():
        raise ValueError("choose a plain study folder with exactly one manifest")
    return markers[0]


def read(root: Path) -> tuple[str, Study | benchmark.Benchmark]:
    key = _marker(root)
    if key == retrieval_study.FILE:
        raise ValueError("count embedding batches separately with --retrieval")
    return key, _READERS[key][0](root)


def _offline(*args, **kwargs) -> Never:
    raise ValueError("collection verification cannot run a model or start a trial")


def _partial(spec: Study, analyze: Callable) -> tuple[dict, dict]:
    path = spec.root / "results.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected the saved partial report")
    data = analyze(spec, details=True) if analyze is study.analyze else analyze(spec)
    if not data["coverage"].get("interrupted") or data["coverage"].get("missing"):
        raise ValueError("expected completed collection with explicit interrupted slots")
    if encode(decode(path.read_text(encoding="utf-8"))) != encode(data):
        raise ValueError("partial report differs from replay")
    file = spec.path if isinstance(spec, review_study.Plan) else spec.file
    # Include every byte of the ungraded prefixes, without giving them a completion receipt.
    return data, {
        "partial_results_sha256": study._hash(path),
        "raw_files_sha256": digest([study._hash(file(i)) for i in range(data["planned"])]),
    }


def _inspect(kind: str, spec: Study | benchmark.Benchmark) -> dict:
    _, verify, analyze = _READERS[kind]
    receipt = spec.root / "receipt.json"
    if receipt.is_symlink():
        raise ValueError("unexpected receipt link")
    holds = spec.root / review_holds.MARKER
    if holds.exists() or holds.is_symlink():
        if not isinstance(spec, review_budgets.Plan):
            raise ValueError("unexpected held reviews")
        data = review_holds.verify(spec)
        hashes = {"review_holds_sha256": study._hash(holds)}
    elif isinstance(spec, benchmark.Benchmark) and (
        (spec.root / "partial.json").exists() or (spec.root / "partial.json").is_symlink()
    ):
        expected = interrupted.interruptions(spec)["interruption_sha256"]
        data = interrupted.finish(spec, expected, _offline, offline=True)
        hashes = {"partial_results_sha256": data["partial_sha256"]}
    elif receipt.is_file():
        data = verify(spec, _offline, _offline, _offline, offline=True)
        hashes = {"receipt_sha256": study._hash(receipt)}
    elif analyze is not None and not isinstance(spec, benchmark.Benchmark):
        data, hashes = _partial(spec, analyze)
    else:
        raise ValueError("missing benchmark receipt")
    if isinstance(spec, benchmark.Benchmark):
        coverage = Counter(data["coverage"]["work"]) + Counter(data["coverage"]["review"])
        ids = [spec.work.sha256, spec.review.sha256]
    else:
        coverage = Counter(data["coverage"])
        ids = [spec.sha256]
    if coverage.total() != data["planned"] or coverage["missing"]:
        raise ValueError("open or mismatched assignment counts")
    graded = sum(coverage[key] for key in ("finished", "budget", "malformed"))
    return {
        "plans": ids,
        "planned": data["planned"],
        "coverage": dict(coverage),
        "ungraded": data["planned"] - graded,
        **hashes,
    }


def _total(group: dict) -> dict:
    coverage = Counter()
    for row in group.values():
        coverage.update(row["coverage"])
    missing = sum(row["ungraded"] for row in group.values())
    return {
        "planned": coverage.total(),
        "graded": coverage.total() - missing,
        "ungraded": missing,
        "coverage": dict(coverage),
    }


def _folder(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name):
        raise ValueError("use one directory name per study")
    return root / name


def _retrieval(root: Path, names: list[str]) -> dict:
    seen: set[str] = set()
    rows = {}
    for name in names:
        folder = _folder(root, name)
        if _marker(folder) != retrieval_study.FILE:
            raise ValueError("expected an embedding study under --retrieval")
        spec = retrieval_study.load(folder)
        if spec.sha256 in seen:
            raise ValueError("retrieval study included twice")
        seen.add(spec.sha256)
        data = retrieval_study.run(spec, None)
        rows[name] = {
            "plans": [spec.sha256],
            "planned": spec.size,
            "coverage": data["coverage"],
            "ungraded": data["ungraded"],
            "receipt_sha256": study._hash(folder / "receipt.json"),
        }
    return {"unit": "pair_batch", "counts": _total(rows), "runs": rows}


def snapshot(root: Path, studies: list[str], checks: list[str], retrieval: list[str] | None = None) -> dict:
    if (not studies and not retrieval) or root.is_symlink():
        raise ValueError("supply studies and a plain runs directory")
    seen = set()
    training: dict[str, plan.Plan] = {}
    transfers = []
    result = {"format": "iraa-collection/2" if retrieval else "iraa-collection/1"}
    for category, names in (("studies", studies), ("checks", checks)):
        rows = {}
        for name in names:
            kind, spec = read(_folder(root, name))
            row = _inspect(kind, spec)
            if seen.intersection(row["plans"]):
                raise ValueError("study included twice")
            seen.update(row["plans"])
            if isinstance(spec, transfer.Transfer):
                transfers.append(spec)
            elif isinstance(spec, benchmark.Benchmark):
                training[spec.work.sha256] = spec.work
            elif isinstance(spec, plan.Plan) and kind == "plan.json":
                training[spec.sha256] = spec
            rows[name] = row
        result[category] = {"counts": _total(rows), "runs": rows}
    if retrieval:
        result["retrieval"] = _retrieval(root, retrieval)
    for evaluation in transfers:
        source = training.get(evaluation.training["study"])
        if source is None:
            raise ValueError("include the worker study used for transfer")
        transfer.check_training(evaluation, source)
    return result


def check(root: Path, index: Path) -> dict:
    if index.is_symlink() or not index.is_file():
        raise ValueError("expected a plain collection index")
    data = decode(index.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") not in ("iraa-collection/1", "iraa-collection/2"):
        raise ValueError("expected a collection index")
    try:
        groups = [list(data[group]["runs"].keys()) for group in ("studies", "checks")]
        if data["format"] == "iraa-collection/2":
            groups.append(list(data["retrieval"]["runs"].keys()))
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("invalid collection groups") from exc
    actual = snapshot(root, *groups)
    if encode(actual) != encode(data):
        raise ValueError("collection differs from the recorded plans, evidence or counts")
    return actual


def main(argv: list[str] | None = None) -> int:
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("index", type=Path)
    app.add_argument("--root", type=Path, default=Path("runs"))
    app.add_argument("--record", nargs="+", help="create an index from these study directories")
    app.add_argument("--checks", nargs="+", help="additional checks excluded from study totals")
    app.add_argument("--retrieval", nargs="+", help="record embedding batches separately from text studies")
    args = app.parse_args(argv)
    try:
        if args.record or args.retrieval:
            result = snapshot(args.root, args.record or [], args.checks or [], args.retrieval)
            with args.index.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
        elif args.checks:
            raise ValueError("use --checks only when recording a new collection")
        else:
            result = check(args.root, args.index)
    except (ValueError, OSError) as exc:
        print(f"collection: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({key: value["counts"] for key, value in result.items() if key != "format"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
