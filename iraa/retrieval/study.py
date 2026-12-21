"""Freeze an embedding study and replay ranks from the original vectors offline."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from .. import domain, endpoint, evidence, local_models, ollama, protocol
from .. import study as files
from ..domain import digest, encode
from ..protocol import decode
from ..transport import ProviderError
from . import ranking, records, vectors
from .records import Pair
from .vectors import Encoder, Provider

FILE = "retrieval.json"


@dataclass(frozen=True)
class Plan:
    root: Path
    actors: tuple[Encoder, ...]
    items: list[Pair]
    sha256: str

    def path(self, index: int) -> Path:
        return self.root / "batches" / f"{index:06d}.jsonl"

    @property
    def size(self) -> int:
        return len(self.actors) * len(self.items)

    def slot(self, index: int) -> tuple[Encoder, Pair]:
        model, pair = divmod(index, len(self.items))
        return self.actors[model], self.items[pair]


def _prepare(
    root: Path, actors: tuple[Encoder, ...], seeds: tuple[int, ...], created: str
) -> tuple[Plan, dict]:
    if not 1 <= len(actors) <= 100 or len({a.name for a in actors}) != len(actors):
        raise ValueError("expected distinct embedding models")
    if len({a.backend for a in actors}) != 1 or len({a.reported for a in actors}) != len(actors):
        raise ValueError("use one service and distinct reported models")
    if datetime.fromisoformat(created).utcoffset() is None:
        raise ValueError("missing study timezone")
    items = records.pairs(seeds)
    modules = (ranking, records, vectors, domain, endpoint, evidence, files, local_models, ollama, protocol)
    package = Path(__file__).resolve().parents[1]
    paths = [Path(__file__), *(Path(m.__file__) for m in modules)]
    manifest = {
        "format": "iraa-retrieval/1",
        "created_utc": created,
        "actors": [asdict(a) for a in actors],
        "seeds": seeds,
        "deadline_ms": vectors.DEADLINE_MS,
        "tasks": [p.signature for p in items],
        "baseline_sha256": digest(ranking.controls(items)),
        "sources": {p.resolve().relative_to(package).as_posix(): files._hash(p) for p in paths},
    }
    spec = Plan(root, actors, items, digest(manifest))
    return spec, {"manifest": manifest, "sha256": spec.sha256}


def freeze(root: Path, actors: tuple[Encoder, ...], seeds: tuple[int, ...]) -> Plan:
    spec, document = _prepare(root, actors, seeds, datetime.now(UTC).isoformat())
    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    (root / "batches").mkdir(mode=0o700)
    with (root / FILE).open("x", encoding="utf-8") as stream:
        evidence._append(stream, document)
    return spec


def load(root: Path) -> Plan:
    path = root / FILE
    if root.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 512_000:
        raise ValueError("expected a plain retrieval plan")
    try:
        document = decode(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or "manifest" not in document:
            raise ValueError("expected a retrieval manifest")
        manifest = document["manifest"]
        actors = tuple(Encoder(**row) for row in manifest["actors"])
        spec, expected = _prepare(root, actors, tuple(manifest["seeds"]), manifest["created_utc"])
        if encode(document) != encode(expected):
            raise ValueError("retrieval plan, tasks or source changed")
        return spec
    except (TypeError, KeyError, AttributeError):
        raise ValueError("malformed retrieval manifest") from None


@dataclass(frozen=True)
class Observation:
    status: str
    outcome: ranking.Outcome | None = None
    tokens: int = 0
    dimensions: int | None = None


def _header(spec: Plan, index: int) -> dict:
    actor, pair = spec.slot(index)
    return {"plan": spec.sha256, "index": index, "model": actor.name, "pair": pair.signature}


def _score(spec: Plan, index: int, body: dict) -> Observation:
    actor, pair = spec.slot(index)
    if body == {"error": "provider_error"} or body == {"error": "timeout"}:
        return Observation(body["error"])
    try:
        batch = vectors.Batch(**body)
        if batch.model != actor.reported:
            raise ValueError("embedding model mismatch")
        outcome = ranking.grade(pair, ranking.cosine(pair, batch.vectors))
        return Observation("finished", outcome, batch.tokens, len(batch.vectors[0]))
    except (TypeError, KeyError, AttributeError):
        raise ValueError("invalid embedding batch") from None


def _record(spec: Plan, index: int, provider: Provider, dimension: int | None) -> Observation:
    actor, pair = spec.slot(index)
    provider.check(actor)
    with spec.path(index).open("x", encoding="utf-8") as stream:
        start = _header(spec, index)
        evidence._append(stream, {"start": start})
        try:
            response = provider.embed(actor, pair.inputs)
            body = asdict(response)
            observed = _score(spec, index, body)
            if dimension is not None and observed.dimensions != dimension:
                raise ValueError("embedding width changed")
        except (TimeoutError, ProviderError, ValueError) as exc:
            body = {"error": "timeout" if isinstance(exc, TimeoutError) else "provider_error"}
            observed = _score(spec, index, body)
        evidence._append(stream, {"response": body, "seal": digest([start, body])})
        return observed


def _read(spec: Plan, index: int) -> Observation:
    path = spec.path(index)
    if path.is_symlink():
        raise ValueError("unexpected retrieval record link")
    if not path.exists():
        return Observation("missing")
    if not path.is_file() or path.stat().st_size > 4_000_000:
        raise ValueError("expected a plain batch of at most 4 MB")
    lines = path.read_text(encoding="utf-8").split("\n")
    if len(lines) < 3 or lines[-1]:
        return Observation("interrupted")
    start = _header(spec, index)
    if len(lines) != 3 or lines[0] != encode({"start": start}):
        raise ValueError("unexpected retrieval reservation")
    row = decode(lines[1])
    if not isinstance(row, dict) or "response" not in row or not isinstance(row["response"], dict):
        raise ValueError("invalid retrieval record")
    body = row["response"]
    if lines[1] != encode({"response": body, "seal": digest([start, body])}):
        raise ValueError("changed retrieval evidence")
    return _score(spec, index, body)


def _read_all(spec: Plan) -> list[Observation]:
    folder = spec.root / "batches"
    expected = {spec.path(i) for i in range(spec.size)}
    if not folder.is_dir() or folder.is_symlink() or set(folder.iterdir()) - expected:
        raise ValueError("missing directory or unexpected retrieval records")
    rows = [_read(spec, i) for i in range(spec.size)]
    for offset in range(0, spec.size, len(spec.items)):
        block = rows[offset : offset + len(spec.items)]
        if len({r.dimensions for r in block if r.dimensions}) > 1:
            raise ValueError("inconsistent vector dimensions for one encoder")
    return rows


def _summary(spec: Plan, rows: list[Observation]) -> dict:
    groups = {}
    width = len(spec.items)
    for n, actor in enumerate(spec.actors):
        block = rows[n * width : (n + 1) * width]
        outcomes = [row.outcome for row in block if row.outcome is not None]
        groups[actor.name] = {
            "coverage": dict(Counter(r.status for r in block)),
            "dimensions": next((r.dimensions for r in block if r.dimensions), None),
            "measured_input_tokens": sum(r.tokens for r in block),
            "scores": ranking.summarize(outcomes) if len(outcomes) == width else None,
        }
    counts = Counter(row.status for row in rows)
    return {
        "format": "iraa-retrieval-results/1",
        "plan_sha256": spec.sha256,
        "planned": spec.size,
        "remaining": counts["missing"],
        "ungraded": spec.size - counts["finished"],
        "coverage": dict(counts),
        "distinct_queries": len({q for pair in spec.items for q in pair.queries}),
        "distinct_pools": len({tuple(sorted(pair.documents)) for pair in spec.items}),
        "bm25": ranking.controls(spec.items),
        "models": groups,
    }


def report(spec: Plan) -> dict:
    return _summary(spec, _read_all(spec))


def _export(spec: Plan, data: dict, offline: bool) -> dict:
    receipt = {
        "format": "iraa-retrieval-receipt/1",
        "results_sha256": digest(data),
        "evidence_sha256": digest([files._hash(spec.path(i)) for i in range(spec.size)]),
    }
    outputs = {"results.json": files._json(data), "receipt.json": files._json(receipt)}
    if offline:
        for name, body in outputs.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != body:
                raise ValueError(f"missing or changed retrieval output: {name}")
    else:
        files._publish(spec.root, outputs)
    return receipt


def run(spec: Plan, provider: Provider | None, limit: int | None = None) -> dict:
    if load(spec.root) != spec:
        raise ValueError("retrieval plan changed after loading")
    if limit is not None and (type(limit) is not int or limit < 1 or provider is None):
        raise ValueError("choose a positive live batch limit")
    rows = _read_all(spec)
    if any(r.status == "interrupted" for r in rows):
        raise ValueError("interrupted embedding reservation, inspect with --report")
    pending = [i for i, r in enumerate(rows) if r.status == "missing"]
    outputs = (spec.root / "results.json", spec.root / "receipt.json")
    if pending and (provider is None or any(p.exists() or p.is_symlink() for p in outputs)):
        raise ValueError("missing batches during verification or after export")
    if provider:
        width = len(spec.items)
        for i in pending[:limit]:
            start = i // width * width
            dimension = next((r.dimensions for r in rows[start : start + width] if r.dimensions), None)
            rows[i] = _record(spec, i, provider, dimension)
            if rows[i].status != "finished":
                raise ProviderError("embedding batch retained and ungraded, check service before resuming")
    result = _summary(spec, rows)
    if result["remaining"]:
        return {**result, "status": "paused"}
    if provider and (load(spec.root) != spec or _read_all(spec) != rows):
        raise ValueError("retrieval records changed during collection")
    receipt = _export(spec, result, provider is None)
    return {**result, "receipt": receipt, "status": "incomplete" if result["ungraded"] else "complete"}
