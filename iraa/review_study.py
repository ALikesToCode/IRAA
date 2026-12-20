"""Freeze, reserve and replay a common set of one-call local reviews."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import evidence, study
from .domain import digest, encode
from .plan import source_hashes
from .protocol import Model, Query, decode
from .review_items import DEADLINE_MS, TOKENS, Proposal, proposals
from .review_scores import Decision, assess, report
from .transport import Infer, ProviderError

_FORMAT = "iraa-review/1"


@dataclass(frozen=True)
class Plan:
    root: Path
    reviewers: tuple[Model, ...]
    items: tuple[Proposal, ...]
    sha256: str

    @property
    def size(self) -> int:
        return len(self.reviewers) * len(self.items)

    def slot(self, index: int) -> tuple[Model, Proposal]:
        reviewer, item = divmod(index, len(self.items))
        return self.reviewers[reviewer], self.items[item]

    def path(self, index: int) -> Path:
        return self.root / "decisions" / f"{index:06d}.jsonl"


def _prepare(
    root: Path, reviewers: tuple[Model, ...], seeds: tuple[int, ...], created: str
) -> tuple[Plan, dict]:
    datetime.fromisoformat(created)
    if not 1 <= len(reviewers) <= 100 or len({m.label for m in reviewers}) != len(reviewers):
        raise ValueError("choose one to 100 distinct reviewers")
    items = tuple(proposals(seeds))
    if len(items) * len(reviewers) > 100_000:
        raise ValueError("split review plans over 100,000 decisions")
    modules = ("packets", "review_items", "review_study", "review_scores", "study", "comparison", "results")
    sources = source_hashes()
    for name in modules:
        path = Path(__file__).with_name(f"{name}.py")
        sources[path.name] = sha256(path.read_bytes()).hexdigest()
    manifest = {
        "format": _FORMAT,
        "created_utc": created,
        "reviewers": [asdict(m) for m in reviewers],
        "seeds": seeds,
        "proposals_sha256": digest([asdict(item) for item in items]),
        "distinct_observations": len({digest(item.public) for item in items}),
        "per_call": TOKENS,
        "deadline_ms": DEADLINE_MS,
        "source": sources,
    }
    plan = Plan(root, reviewers, items, digest(manifest))
    return plan, {"manifest": manifest, "sha256": plan.sha256}


def freeze(root: Path, reviewers: tuple[Model, ...], seeds: tuple[int, ...]) -> Plan:
    plan, doc = _prepare(root, reviewers, seeds, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "decisions").mkdir(mode=0o700)
    with (root / "reviews.json").open("x", encoding="utf-8") as stream:
        stream.write(encode(doc) + "\n")
    return plan


def load(root: Path) -> Plan:
    path = root / "reviews.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain reviews.json")
    try:
        doc = decode(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("expected review manifest")
        manifest = doc["manifest"]
        actors = tuple(Model(**row) for row in manifest["reviewers"])
        plan, expected = _prepare(root, actors, tuple(manifest["seeds"]), manifest["created_utc"])
        if encode(doc) != encode(expected):
            raise ValueError("review plan, proposals, or source changed")
        return plan
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed review plan") from exc


def _start(plan: Plan, index: int, request: Query) -> dict:
    return {"plan": plan.sha256, "index": index, "request": request.signature}


def _record(plan: Plan, index: int, infer: Infer) -> Decision:
    actor, item = plan.slot(index)
    request = item.request(actor)
    with plan.path(index).open("x", encoding="utf-8") as stream:
        start = _start(plan, index, request)
        evidence._append(stream, {"start": start})
        turn = evidence._inference(infer, request, DEADLINE_MS)
        body = asdict(turn)
        evidence._append(stream, {"turn": body, "seal": digest([start, body])})
    return assess(index, actor.label, item, turn)


def _read(plan: Plan, index: int) -> Decision:
    actor, item = plan.slot(index)
    path = plan.path(index)
    if path.is_symlink():
        raise ValueError(f"unexpected symlink at review {index}")
    if not path.exists():
        return Decision(index, actor.label, item, "missing", None, None)
    if path.stat().st_size > 1_000_000:
        raise ValueError(f"oversized review {index}")
    lines = path.read_text(encoding="utf-8").split("\n")
    if len(lines) < 3 or lines[-1]:
        return Decision(index, actor.label, item, "interrupted", None, None)
    request = item.request(actor)
    start = _start(plan, index, request)
    try:
        first, last = (decode(line) for line in lines[:-1])
        if not isinstance(last, dict) or encode(first) != encode({"start": start}):
            raise ValueError("unexpected review reservation")
        turn = evidence._turn(last)
        body = asdict(turn)
        expected = {"turn": body, "seal": digest([start, body])}
        if encode(last) != encode(expected) or turn.request_sha256 != request.signature:
            raise ValueError("review seal mismatch")
        return assess(index, actor.label, item, turn)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"invalid review evidence at {index}") from exc


def _read_all(plan: Plan) -> Iterator[Decision]:
    if load(plan.root) != plan:
        raise ValueError("review plan changed since loading")
    folder = plan.root / "decisions"
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("invalid decisions folder")
    expected = {plan.path(i) for i in range(plan.size)}
    if any(p.is_symlink() or not p.is_file() or p not in expected for p in folder.iterdir()):
        raise ValueError("unexpected decision files")
    for index in range(plan.size):
        yield _read(plan, index)


def analyze(plan: Plan) -> dict:
    return {"plan_sha256": plan.sha256, **report(list(_read_all(plan)))}


def _save(plan: Plan, data: dict, offline: bool) -> dict:
    scores = study._json(data)
    receipt = {
        "format": "iraa-review-receipt/1",
        "plan_sha256": plan.sha256,
        "planned": plan.size,
        "coverage": data["coverage"],
        "ungraded": data["ungraded"],
        "decisions_sha256": digest([study._hash(plan.path(i)) for i in range(plan.size)]),
        "results_sha256": sha256(scores).hexdigest(),
    }
    files = {"results.json": scores, "receipt.json": study._json(receipt)}
    if offline:
        for name, contents in files.items():
            path = plan.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != contents:
                raise ValueError(f"missing or changed output: {name}")
    else:
        study._publish(plan.root, files)
    return receipt


def complete(
    plan: Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    *,
    offline: bool = False,
) -> dict:
    initial = list(_read_all(plan))
    pending = [r.index for r in initial if r.status == "missing"]
    exports = [plan.root / name for name in ("results.json", "receipt.json")]
    if pending and (offline or any(p.exists() or p.is_symlink() for p in exports)):
        raise ValueError(f"{len(pending)} missing decisions with offline verification or an existing export")
    if any(r.status == "interrupted" for r in initial):
        raise ValueError("interrupted review, inspect with --report")
    for index in pending:
        actor, _ = plan.slot(index)
        if resolve(actor.label) != actor:
            raise ValueError(f"reviewer changed since freeze: {actor.label}")
        result = _record(plan, index, infer)
        progress(index + 1, plan.size, result.status)
        if result.status == "provider_error":
            raise ProviderError("review retained. Check service before resuming untouched assignments")
    data = analyze(plan)
    if {"missing", "interrupted"} & data["coverage"].keys():
        raise ValueError("missing or interrupted review at export")
    return {**_save(plan, data, offline), "new_decisions": len(pending)}
