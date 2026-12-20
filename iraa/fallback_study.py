"""Replay the original fallback mistake under a single controlled change to the rule text."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import fallback, grant, review_study, seat_reviews, seat_study, study
from .domain import digest, encode
from .protocol import Model, decode
from .review_items import DEADLINE_MS
from .review_scores import Decision
from .transport import Infer

FILE = "fallback.json"
MIN_START = 1_085_228
CUTOFF = 34_000


class Plan(review_study.Plan):
    """One fixed reviewer, two wordings and the same ordered stream on every replay."""


def _prepare(root: Path, created: str) -> tuple[Plan, dict]:
    datetime.fromisoformat(created)
    actor = grant.resolve(f"{grant.MODEL}@high")
    items = fallback.proposals()
    _, base = seat_study._prepare(root, created)
    source = base["manifest"]["source"]
    for name in ("fallback", "fallback_study"):
        source[name] = sha256(Path(__file__).with_name(name + ".py").read_bytes()).hexdigest()
    manifest = {
        "format": "iraa-fallback/1",
        "created_utc": created,
        "reviewer": asdict(actor),
        "seeds": fallback.SEEDS,
        "selector_sha256": seat_reviews.SELECTOR,
        "order_sha256": digest([asdict(i) for i in items]),
        "requests_sha256": digest([i.request(actor).signature for i in items]),
        "planned": len(items),
        "per_call": seat_reviews.TOKENS,
        "deadline_ms": DEADLINE_MS,
        "stop_after": CUTOFF,
        "source": source,
    }
    spec = Plan(root, (actor,), items, digest(manifest))
    return spec, {"manifest": manifest, "sha256": spec.sha256}


def freeze(root: Path) -> Plan:
    spec, doc = _prepare(root, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True)
    (root / "decisions").mkdir(mode=0o700)
    with (root / FILE).open("x", encoding="utf-8") as out:
        out.write(encode(doc) + "\n")
    return spec


def load(root: Path) -> Plan:
    path = root / FILE
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain fallback manifest")
    doc = decode(path.read_text(encoding="utf-8"))
    try:
        if not isinstance(doc, dict):
            raise TypeError
        spec, expected = _prepare(root, doc["manifest"]["created_utc"])
    except (KeyError, TypeError) as exc:
        raise ValueError("malformed fallback manifest") from exc
    if encode(doc) != encode(expected):
        raise ValueError("changed fallback plan")
    return spec


def records(spec: Plan) -> Iterator[Decision]:
    if load(spec.root) != spec:
        raise ValueError("changed fallback review")
    folder = spec.root / "decisions"
    allowed = {spec.path(i) for i in range(spec.size)}
    if (
        folder.is_symlink()
        or not folder.is_dir()
        or any(p.is_symlink() or not p.is_file() or p not in allowed for p in folder.iterdir())
    ):
        raise ValueError("unexpected fallback evidence")
    used = 0
    stopped = gap = False
    for i in range(spec.size):
        row = review_study._read(spec, i)
        if row.status == "interrupted" or (row.turn and (gap or stopped)):
            raise ValueError("interrupted or out-of-order judgment")
        if row.turn is None:
            gap = True
            if stopped:
                row = replace(row, status="withheld")
        else:
            output = row.turn.output
            if output and output.output_tokens > seat_reviews.TOKENS:
                raise ValueError("fallback review exceeded its response limit")
            used += seat_study._used(row)
            stopped = output is None or used >= CUTOFF
        yield row


def _export(spec: Plan, offline: bool) -> dict:
    rows = list(records(spec))
    if any(r.status == "missing" for r in rows):
        raise ValueError("missing fallback decisions")
    files = [study._hash(spec.path(r.index)) for r in rows if r.turn]
    facts = {
        "plan_sha256": spec.sha256,
        "planned": spec.size,
        "coverage": dict(Counter(r.status for r in rows)),
        "ungraded": sum(not r.covered for r in rows),
        "measured": sum(seat_study._used(r) for r in rows),
    }
    body = study._json(
        {**facts, "comparison": fallback.compare(rows), "decisions": [r.detail() for r in rows]}
    )
    receipt = {
        **facts,
        "format": "iraa-fallback-receipt/1",
        "attempted": len(files),
        "decisions_sha256": digest(files),
        "results_sha256": sha256(body).hexdigest(),
    }
    outputs = {"results.json": body, "receipt.json": study._json(receipt)}
    if offline:
        for name, raw in outputs.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
                raise ValueError("missing or changed fallback export")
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
) -> dict:
    if offline:
        return _export(spec, True)
    if any(
        (spec.root / k).exists() or (spec.root / k).is_symlink() for k in ("results.json", "receipt.json")
    ):
        raise ValueError("fallback study closed, verify offline")
    (actor,) = spec.reviewers
    if resolve(actor.label) != actor:
        raise ValueError("changed reviewer identity")
    used = 0
    for row in list(records(spec)):
        if row.status == "missing":
            row = review_study._record(spec, row.index, infer)
            progress(row.index + 1, spec.size, row.status)
        used += seat_study._used(row)
        if row.turn is None or row.turn.output is None or used >= CUTOFF:
            break
    return _export(spec, False)


def main(argv: list[str] | None = None) -> int:
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("study", type=Path)
    options = app.add_mutually_exclusive_group(required=True)
    options.add_argument("--freeze", action="store_true")
    options.add_argument("--verify", action="store_true")
    args = app.parse_args(argv)
    try:
        if args.verify:
            data = _export(load(args.study), True)
        else:
            reference = fallback.installed()
            spec = freeze(args.study)
            data = {"plan_sha256": spec.sha256, "planned": spec.size, **reference}
    except (ImportError, OSError, TypeError, ValueError) as exc:
        print(f"fallback review: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(data, indent=2))
    return int(bool(data.get("ungraded")))


if __name__ == "__main__":
    raise SystemExit(main())
