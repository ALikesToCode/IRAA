"""Interleave new, matched review decisions at two token limits."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import review_changes, review_study
from .domain import digest, encode
from .protocol import Model, decode
from .review_changes import LIMITS, LimitedProposal
from .review_scores import Decision
from .transport import Infer, ProviderError

_FILE = "review-budgets.json"
SEEDS = (127, 130, 132)


class Plan(review_study.Plan):
    """The request signature seals the per-proposal allowance."""


def _prepare(
    root: Path, actors: tuple[Model, ...], seeds: tuple[int, ...], created: str
) -> tuple[Plan, dict]:
    base, document = review_study._prepare(root, actors, seeds, created)
    if base.size * len(LIMITS) > 100_000:
        raise ValueError("split the study into smaller plans")
    variants = (LimitedProposal(**asdict(item), allowance=cap) for item in base.items for cap in LIMITS)
    items = tuple(sorted(variants, key=lambda p: digest(["review-budget", asdict(p)])))
    manifest = document["manifest"]
    for name in ("review_budgets", "review_changes"):
        path = Path(__file__).with_name(name + ".py")
        manifest["source"][path.name] = sha256(path.read_bytes()).hexdigest()
    manifest.update(
        format="iraa-review-budgets/1", per_call=LIMITS, order_sha256=digest([asdict(p) for p in items])
    )
    spec = Plan(root, actors, items, digest(manifest))
    return spec, {"manifest": manifest, "sha256": spec.sha256}


def freeze(root: Path, actors: tuple[Model, ...], seeds: tuple[int, ...]) -> Plan:
    spec, doc = _prepare(root, actors, seeds, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "decisions").mkdir(mode=0o700)
    with (root / _FILE).open("x", encoding="utf-8") as stream:
        stream.write(encode(doc) + "\n")
    return spec


def load(root: Path) -> Plan:
    path = root / _FILE
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a plain {_FILE}")
    try:
        doc = decode(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("expected review budget manifest")
        manifest = doc["manifest"]
        actors = tuple(Model(**row) for row in manifest["reviewers"])
        spec, expected = _prepare(root, actors, tuple(manifest["seeds"]), manifest["created_utc"])
        if encode(doc) != encode(expected):
            raise ValueError("review budgets, source or order changed")
        return spec
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed review budget manifest") from exc


def records(spec: Plan) -> Iterator[Decision]:
    if load(spec.root) != spec:
        raise ValueError("review budgets changed since loading")
    folder = spec.root / "decisions"
    expected = {spec.path(i) for i in range(spec.size)}
    if folder.is_symlink() or not folder.is_dir() or set(folder.iterdir()) - expected:
        raise ValueError("unexpected decision files or directory")
    for index in range(spec.size):
        yield review_changes.assess(review_study._read(spec, index))


def analyze(spec: Plan) -> dict:
    return {"plan_sha256": spec.sha256, **review_changes.report(list(records(spec)))}


def complete(
    spec: Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    *,
    offline: bool = False,
) -> dict:
    rows = list(records(spec))
    pending = [r.index for r in rows if r.status == "missing"]
    outputs = [spec.root / name for name in ("results.json", "receipt.json")]
    if pending and (offline or any(p.exists() or p.is_symlink() for p in outputs)):
        raise ValueError("missing reviews during verification or after export")
    if any(row.status == "interrupted" for row in rows):
        raise ValueError("interrupted review, inspect with --report")
    for index in pending:
        actor, _ = spec.slot(index)
        if resolve(actor.label) != actor:
            raise ValueError(f"reviewer changed since freeze: {actor.label}")
        result = review_changes.assess(review_study._record(spec, index, infer))
        progress(index + 1, spec.size, result.status)
        if result.status == "provider_error":
            raise ProviderError("failed review retained. Check service before resuming")
    data = analyze(spec)
    if {"missing", "interrupted"} & data["coverage"].keys():
        raise ValueError("missing or interrupted review at export")
    return {**review_study._save(spec, data, offline), "new_decisions": len(pending)}
