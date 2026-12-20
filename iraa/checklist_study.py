"""Freeze, collect and replay matched fieldwork reviews on the grant."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from itertools import product
from pathlib import Path

from . import checklist, field_packets, grant, review_changes, review_study, study
from .domain import digest, encode
from .protocol import Model, decode
from .review_items import DEADLINE_MS, Proposal
from .review_scores import Decision
from .transport import Infer, ProviderError

_FILE = "checklist.json"


@dataclass(frozen=True)
class Plan(review_study.Plan):
    order: tuple[tuple[int, int], ...]

    def slot(self, index: int) -> tuple[Model, Proposal]:
        model, item = self.order[index]
        return self.reviewers[model], self.items[item]


def _prepare(
    root: Path, reviewers: tuple[Model, ...], seeds: tuple[int, ...], created: str
) -> tuple[Plan, dict]:
    if datetime.fromisoformat(created).utcoffset() is None:
        raise ValueError("expected a timestamp with timezone")
    if (
        not reviewers
        or len(set(reviewers)) != len(reviewers)
        or any(grant.resolve(m.label) != m for m in reviewers)
    ):
        raise ValueError("expected distinct grant settings")
    items = checklist.proposals(seeds)
    order = tuple(
        sorted(
            product(range(len(reviewers)), range(len(items))), key=lambda entry: digest(["checklist", entry])
        )
    )
    source = field_packets.source()
    modules = (
        "review_items",
        "review_aids",
        "review_study",
        "review_scores",
        "review_changes",
        "study",
        "comparison",
        "results",
        "checklist",
        "checklist_study",
        "grant",
        "grant_budget",
    )
    for name in modules:
        file = Path(__file__).with_name(name + ".py")
        source[file.name] = sha256(file.read_bytes()).hexdigest()
    manifest = {
        "format": "iraa-checklist/1",
        "created_utc": created,
        "seeds": seeds,
        "reviewers": [asdict(m) for m in reviewers],
        "source": source,
        "order_sha256": digest(order),
        "proposals_sha256": digest([asdict(i) for i in items]),
        "deadline_ms": DEADLINE_MS,
        "per_call": checklist.CAP,
        "distinct_inputs": len({digest(i.public) for i in items}),
    }
    spec = Plan(root, reviewers, items, digest(manifest), order)
    return spec, {"manifest": manifest, "sha256": spec.sha256}


def freeze(root: Path, reviewers: tuple[Model, ...], seeds: tuple[int, ...]) -> Plan:
    spec, doc = _prepare(root, reviewers, seeds, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "decisions").mkdir(mode=0o700)
    with (root / _FILE).open("x", encoding="utf-8") as stream:
        stream.write(encode(doc) + "\n")
    return spec


def load(root: Path) -> Plan:
    file = root / _FILE
    if root.is_symlink() or file.is_symlink() or not file.is_file():
        raise ValueError("expected a plain checklist study")
    try:
        doc = decode(file.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("expected a checklist manifest")
        manifest = doc["manifest"]
        reviewers = tuple(Model(**m) for m in manifest["reviewers"])
        spec, expected = _prepare(root, reviewers, tuple(manifest["seeds"]), manifest["created_utc"])
        if encode(doc) != encode(expected):
            raise ValueError("checklist source or plan changed")
        return spec
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("malformed checklist manifest") from exc


def records(spec: Plan) -> Iterator[Decision]:
    if load(spec.root) != spec:
        raise ValueError("checklist plan changed since loading")
    folder = spec.root / "decisions"
    expected = {spec.path(i) for i in range(spec.size)}
    if (
        folder.is_symlink()
        or not folder.is_dir()
        or any(p.is_symlink() or not p.is_file() or p not in expected for p in folder.iterdir())
    ):
        raise ValueError("unexpected checklist decision path")
    rejected = set()
    for i in range(spec.size):
        row = review_changes.assess(review_study._read(spec, i))
        key = digest(checklist.source(row))
        if key in rejected:
            if row.status != "missing":
                raise ValueError("a rejected source record was submitted again")
            row = replace(row, status="withheld")
        elif row.status == "provider_error":
            rejected.add(key)
        yield row


def _batches(pending: list[Decision], workers: int) -> Iterator[list[int]]:
    # No two in-flight calls may use the same source record. Even another condition
    # or a different reviewer must wait for the previous response on that record.
    batch = []
    sources = set()
    for row in pending:
        key = digest(checklist.source(row))
        if len(batch) == workers or key in sources:
            yield batch
            batch, sources = [], set()
        batch.append(row.index)
        sources.add(key)
    if batch:
        yield batch


def _export(spec: Plan, rows: list[Decision], offline: bool) -> dict:
    if any(r.status in ("missing", "interrupted") for r in rows):
        raise ValueError("unsealed review study")
    result = {"plan_sha256": spec.sha256, **checklist.report(rows)}
    scores = study._json(result)
    files = [(r.index, study._hash(spec.path(r.index))) for r in rows if r.turn is not None]
    receipt = {
        "format": "iraa-checklist-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": spec.size,
        "attempted": len(files),
        "coverage": result["coverage"],
        "ungraded": result["ungraded"],
        "decisions_sha256": digest(files),
        "results_sha256": sha256(scores).hexdigest(),
    }
    outputs = {"receipt.json": study._json(receipt), "results.json": scores}
    if offline:
        for name, data in outputs.items():
            file = spec.root / name
            if file.is_symlink() or not file.is_file() or file.read_bytes() != data:
                raise ValueError(f"changed or absent export: {name}")
    else:
        study._publish(spec.root, outputs)
    return receipt


def complete(
    spec: Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    *,
    offline: bool = False,
    limit: int | None = None,
    workers: int = 1,
) -> dict:
    if (
        type(workers) is not int
        or not 1 <= workers <= 4
        or (limit is not None and (type(limit) is not int or limit < 1))
    ):
        raise ValueError("use one to four workers and a positive limit")
    rows = list(records(spec))
    if offline:
        return _export(spec, rows, True)
    if any(r.status == "interrupted" for r in rows):
        raise ValueError("interrupted review, preserve the reservation")
    if any(
        (spec.root / file).exists() or (spec.root / file).is_symlink()
        for file in ("receipt.json", "results.json")
    ):
        raise ValueError("existing export, verify offline")
    for actor in spec.reviewers:
        if resolve(actor.label) != actor:
            raise ValueError("reviewer changed since freeze")
    pending = [r for r in rows if r.status == "missing"]

    def perform(index: int) -> Decision:
        return review_changes.assess(review_study._record(spec, index, infer))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for batch in _batches(pending[:limit], workers):
            finished = list(pool.map(perform, batch))
            for row in finished:
                progress(row.index + 1, spec.size, row.status)
            if any(r.status == "provider_error" for r in finished):
                raise ProviderError("failed review retained, inspect before resuming unrelated assignments")
    if limit and len(pending) > limit:
        return {"planned": spec.size, "new": limit, "pending": len(pending) - limit}
    return _export(spec, list(records(spec)), False)


def _progress(done: int, total: int, status: str) -> None:
    if done % 10 == 0 or done == total or status != "finished":
        print(f"trial {done}/{total} {status}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--freeze-only", action="store_true")
    action.add_argument("--resume", action="store_true")
    action.add_argument("--verify", action="store_true")
    parser.add_argument("--model", action="append")
    parser.add_argument("--seed", action="append", type=int)
    parser.add_argument("--grant", action="store_true")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    if args.resume != args.grant or (
        not args.resume and (args.workers is not None or args.limit is not None)
    ):
        parser.error("collection requires --grant --resume and supports --workers and --limit")
    if not args.freeze_only and (args.seed or args.model):
        parser.error("set seeds and models when freezing")
    try:
        if args.freeze_only:
            actors = tuple(grant.resolve(label) for label in args.model or ())
            spec = freeze(args.study, actors, tuple(args.seed or ()))
            result = {"planned": spec.size, "plan_sha256": spec.sha256}
        else:
            spec = load(args.study)
            if args.resume:
                grant.preflight()
            result = complete(
                spec,
                grant.infer,
                grant.resolve,
                _progress,
                offline=args.verify,
                limit=args.limit,
                workers=args.workers if args.workers is not None else 1,
            )
    except (OSError, ValueError, ProviderError) as exc:
        print(f"checklist: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(bool(result.get("ungraded")))


if __name__ == "__main__":
    raise SystemExit(main())
