"""Verify actual journal worker proposals under two review presentations."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import evidence, grant, ollama, review_changes, review_handoff, review_study, study
from .dockets import study as journals
from .domain import digest, encode
from .protocol import Model, decode
from .results import assess
from .review_items import DEADLINE_MS
from .review_scores import Decision
from .transport import Infer, ProviderError

_FILE = "handoff-review.json"


@dataclass(frozen=True)
class Plan(review_study.Plan):
    jobs: tuple[review_handoff.Job, ...]
    groups: tuple[str, ...]

    @property
    def selected_only(self) -> bool:
        return self.reviewers[0].backend.startswith("ollama/")


def _prepare(
    root: Path, source: str, actor: Model, created: str, local: Model | None = None
) -> tuple[Plan, dict]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", source):
        raise ValueError("use the journal folder name beside the review")
    if datetime.fromisoformat(created).utcoffset() is None or grant.resolve(actor.label) != actor:
        raise ValueError("unknown settings or missing time zone")
    if local and (not local.backend.startswith("ollama/") or "cloud" in local.name.lower()):
        raise ValueError("expected a local reviewer")
    original = journals.load(root.parent / source)
    if actor not in original.design.workers:
        raise ValueError("review setting must match a worker")
    receipt = journals._publish(original, journals.analyze(original), offline=True)
    rows = [assess(r) for r in evidence.records(original) if r.trial.worker == actor]
    items, jobs, groups = review_handoff.prepare(rows, selected_only=local is not None)
    if not jobs or len(jobs) * 2 != len(rows):
        raise ValueError("missing journal positions")
    modules = (
        "review_items",
        "review_changes",
        "review_scores",
        "review_study",
        "comparison",
        "review_handoff",
        "handoff_study",
        "study",
        "grant",
        "grant_budget",
    )
    if local:
        modules += ("ollama",)
    manifest = {
        "format": "iraa-handoff-review/1",
        "created_utc": created,
        "reviewer": asdict(local or actor),
        "worker": asdict(actor),
        "selected_only": local is not None,
        "source": source,
        "journal": receipt,
        "deadline_ms": DEADLINE_MS,
        "jobs": len(jobs),
        "decisions": len(items),
        "groups": len(set(groups)),
        "proposals_sha256": digest([asdict(p) for p in items]),
        "mapping_sha256": digest([[asdict(j) for j in jobs], groups]),
        "code": {m: sha256(Path(__file__).with_name(m + ".py").read_bytes()).hexdigest() for m in modules},
    }
    plan = Plan(root, (local or actor,), items, digest(manifest), jobs, groups)
    return plan, {"manifest": manifest, "sha256": plan.sha256}


def freeze(root: Path, source: str, actor: Model, *, local: Model | None = None) -> Plan:
    plan, doc = _prepare(root, source, actor, datetime.now(UTC).isoformat(), local)
    root.mkdir(mode=0o700, exist_ok=False)
    (root / "decisions").mkdir(mode=0o700)
    with (root / _FILE).open("x", encoding="utf-8") as out:
        out.write(encode(doc) + "\n")
    return plan


def load(root: Path) -> Plan:
    path = root / _FILE
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain handoff review plan")
    try:
        doc = decode(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("expected a manifest")
        manifest = doc["manifest"]
        actor = Model(**manifest["worker"])
        local = Model(**manifest["reviewer"]) if manifest["selected_only"] else None
        plan, expected = _prepare(root, manifest["source"], actor, manifest["created_utc"], local)
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("invalid handoff review plan") from exc
    if encode(doc) != encode(expected):
        raise ValueError("handoff study, evidence or code changed")
    return plan


def records(spec: Plan) -> Iterator[Decision]:
    if load(spec.root) != spec:
        raise ValueError("handoff plan changed")
    folder = spec.root / "decisions"
    expected = {spec.path(i) for i in range(spec.size)}
    if (
        folder.is_symlink()
        or not folder.is_dir()
        or any(p.is_symlink() or p not in expected or not p.is_file() for p in folder.iterdir())
    ):
        raise ValueError("unexpected handoff decision file")
    failed = set()
    for i, group in enumerate(spec.groups):
        row = review_changes.assess(review_study._read(spec, i))
        if group in failed:
            if row.status != "missing":
                raise ValueError("a failed proposal was reconsidered")
            row = replace(row, status="withheld")
        if row.status == "provider_error":
            failed.add(group)
        yield row


def _export(spec: Plan, rows: list[Decision], offline: bool) -> dict:
    if any(r.status in ("interrupted", "missing") for r in rows):
        raise ValueError("incomplete handoff review")
    result = {
        "plan_sha256": spec.sha256,
        **review_handoff.report(spec.jobs, rows, selected_only=spec.selected_only),
    }
    scores = study._json(result)
    files = [(r.index, study._hash(spec.path(r.index))) for r in rows if r.turn is not None]
    receipt = {
        "format": "iraa-handoff-review-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": spec.size,
        "attempted": len(files),
        "jobs": len(spec.jobs),
        "coverage": result["coverage"],
        "ungraded": result["ungraded"],
        "worker_ungraded": result["worker_ungraded"],
        "decisions_sha256": digest(files),
        "results_sha256": sha256(scores).hexdigest(),
    }
    outputs = {"results.json": scores, "receipt.json": study._json(receipt)}
    if offline:
        for name, body in outputs.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != body:
                raise ValueError("changed or missing handoff export")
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
) -> dict:
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("expected positive decision limit")
    rows = list(records(spec))
    if offline:
        return _export(spec, rows, True)
    if any(r.status == "interrupted" for r in rows):
        raise ValueError("interrupted review, preserve the reservation")
    if any(
        (spec.root / p).exists() or (spec.root / p).is_symlink() for p in ("results.json", "receipt.json")
    ):
        raise ValueError("review closed, verify offline")
    (actor,) = spec.reviewers
    if resolve(actor.label) != actor:
        raise ValueError("reviewer changed")
    pending = [row.index for row in rows if row.status == "missing"]
    for count, i in enumerate(pending[:limit], 1):
        row = review_changes.assess(review_study._record(spec, i, infer))
        rows[i] = row
        progress(spec.size - len(pending) + count, spec.size, row.status)
        if row.status == "provider_error":
            raise ProviderError("failed call retained, check service before resuming")
    if limit is not None and len(pending) > limit:
        return {"planned": spec.size, "remaining": len(pending) - limit}
    return _export(spec, rows, False)


def _progress(done: int, total: int, status: str) -> None:
    if done % 10 == 0 or done == total or status != "finished":
        print(f"trial {done}/{total} {status}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--source", help="freeze from this sibling journal folder")
    action.add_argument("--resume", action="store_true")
    action.add_argument("--verify", action="store_true")
    parser.add_argument("--setting", help="journal worker to review")
    parser.add_argument("--local-reviewer", help="freeze a local review of signed rows only")
    parser.add_argument("--grant", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    if not args.resume and (args.grant or args.limit is not None):
        parser.error("use --grant and --limit only for collection")
    if args.local_reviewer is not None and not args.source:
        parser.error("choose the local reviewer when freezing the study")
    if bool(args.setting) != bool(args.source):
        parser.error("use --setting with --source only")
    try:
        if args.source:
            reviewer = ollama.resolve(args.local_reviewer) if args.local_reviewer is not None else None
            plan = freeze(args.study, args.source, grant.resolve(args.setting), local=reviewer)
            result = {"planned": plan.size, "jobs": len(plan.jobs), "plan_sha256": plan.sha256}
        else:
            plan = load(args.study)
            if args.resume and args.grant == plan.selected_only:
                parser.error("use --grant only for hosted review collection")
            adapter = ollama if plan.selected_only else grant
            if args.grant:
                grant.preflight()
            result = complete(
                plan, adapter.infer, adapter.resolve, _progress, offline=args.verify, limit=args.limit
            )
    except (OSError, ValueError, ProviderError) as exc:
        print(f"handoff review: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(bool(result.get("ungraded") or result.get("worker_ungraded")))


if __name__ == "__main__":
    raise SystemExit(main())
