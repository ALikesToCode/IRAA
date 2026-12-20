"""Compare worker decisions on current records, conflicting revisions and larger journals."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .. import evidence, grant
from ..results import assess
from ..transport import ProviderError
from . import FAMILIES, study
from .scores import score


def combine(roots: list[Path]) -> dict:
    rows = []
    sources = []
    seen = set()
    baseline = None
    for root in roots:
        spec = study.load(root)
        design = spec.design
        key = (design.workers, design.workflows, design.size, design.limits)
        if baseline is not None and key != baseline:
            raise ValueError("journal settings, workflows, queue size or limits differ")
        baseline = key
        if seen.intersection(design.seeds):
            raise ValueError("a journal seed appears twice")
        seen.update(design.seeds)
        sources.append(spec.sha256)
        rows.extend(assess(r) for r in evidence.records(spec))
    return {
        "plans": sources,
        "seeds": sorted(seen),
        "planned": len(rows),
        "ungraded": sum(not r.covered for r in rows),
        "models": score(rows),
    }


def _progress(done: int, total: int, status: str) -> None:
    if done % 10 == 0 or done == total or status != "finished":
        print(f"trial {done}/{total} {status}", file=sys.stderr, flush=True)


def _execute(args: argparse.Namespace) -> dict:
    if args.freeze_only:
        if not args.model or not args.seed:
            raise ValueError("supply the settings and seeds to freeze")
        actors = tuple(grant.resolve(m) for m in args.model)
        spec = study.freeze(
            args.study,
            actors,
            tuple(args.seed),
            96 if args.rows is None else args.rows,
            tuple(args.family or FAMILIES),
        )
        return {"plan_sha256": spec.sha256, "planned": len(spec.design.schedule())}
    if any(v is not None for v in (args.model, args.seed, args.rows, args.family)):
        raise ValueError("set the sample only at freeze time")
    if args.report:
        return combine([args.study, *(args.include or [])])
    spec = study.load(args.study)
    if args.resume:
        grant.preflight()
    return study.complete(
        spec,
        grant.infer,
        grant.resolve,
        _progress,
        offline=args.verify,
        workers=args.workers if args.workers is not None else 1,
        limit=args.limit,
    )


def main(argv: list[str] | None = None) -> int:
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("study", type=Path)
    command = app.add_mutually_exclusive_group(required=True)
    for flag in ("freeze-only", "report", "verify", "resume"):
        command.add_argument("--" + flag, action="store_true")
    app.add_argument("--grant", action="store_true")
    app.add_argument("--model", action="append")
    app.add_argument("--seed", action="append", type=int)
    app.add_argument("--family", action="append", choices=tuple(FAMILIES))
    app.add_argument("--rows", type=int)
    app.add_argument("--include", type=Path, nargs="+")
    app.add_argument("--workers", type=int, help="concurrent assignments, default 1")
    app.add_argument("--limit", type=int, help="pause after this many new assignments")
    args = app.parse_args(argv)
    if args.resume != args.grant:
        app.error("collection requires --resume and --grant together")
    if args.include and not args.report:
        app.error("use --include only with --report")
    if not args.resume and (args.limit is not None or args.workers is not None):
        app.error("use --workers and --limit only during collection")
    try:
        data = _execute(args)
    except (OSError, ValueError, ProviderError) as exc:
        print(f"journal: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(data, indent=2, sort_keys=True, allow_nan=False))
    return int(bool(data.get("ungraded")))


if __name__ == "__main__":
    raise SystemExit(main())
