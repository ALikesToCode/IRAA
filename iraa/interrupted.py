"""Keep abandoned reservations ungraded while finishing untouched local assignments."""

from __future__ import annotations

from pathlib import Path

from . import batch, benchmark, evidence, guide, ollama, review_study, study
from .domain import digest, encode
from .transport import ProviderError


def _gap(path: Path, role: str, index: int, start: dict) -> dict:
    # A malformed header cannot establish which assignment was reserved.
    with path.open("rb") as stream:
        if stream.readline(8192) != (encode({"start": start}) + "\n").encode():
            raise ValueError(f"cannot identify interrupted {role} reservation at {index}")
    return {"role": role, "index": index, "sha256": study._hash(path)}


def interruptions(spec: benchmark.Benchmark) -> dict:
    gaps = []
    for record in evidence.records(spec.work):
        if record.status == "interrupted":
            i = record.index
            start = evidence._header(spec.work, i, record.trial)
            gaps.append(_gap(spec.work.file(i), "work", i, start))
    for decision in review_study._read_all(spec.review):
        if decision.status == "interrupted":
            i = decision.index
            actor, item = spec.review.slot(i)
            start = review_study._start(spec.review, i, item.request(actor))
            gaps.append(_gap(spec.review.path(i), "review", i, start))
    if not gaps:
        raise ValueError("no interrupted reservations")
    return {"interruptions": gaps, "interruption_sha256": digest([spec.document(), gaps])}


def report(spec: benchmark.Benchmark) -> dict:
    status = benchmark.status(spec)
    if any(c.get("interrupted") for c in status["coverage"].values()):
        try:
            status.update(interruptions(spec))
        except ValueError as exc:
            # Keep the existing coverage report usable even for an empty reservation.
            status["recovery_error"] = str(exc)
    return status


def _validate(spec: benchmark.Benchmark, expected: str) -> dict:
    if benchmark.load(spec.root) != spec or not all(
        m.backend.startswith("ollama/") for m in spec.work.design.workers
    ):
        raise ValueError("only unchanged local Ollama studies can retain interrupted assignments")
    status = report(spec)
    if not expected or status.get("interruption_sha256") != expected:
        raise ValueError("interrupted reservations changed or invalid, inspect with --report")
    for name in ("receipt.json", "guide.html"):
        path = spec.root / name
        if path.exists() or path.is_symlink():
            raise ValueError("cannot replace a normal benchmark export")
    if status["remaining"]:
        paths = [spec.root / name for name in ("partial.json", "partial.html")]
        if benchmark._exported(spec, status["coverage"]) or any(p.exists() or p.is_symlink() for p in paths):
            raise ValueError("missing assignments after export")
    return status


def _collect(spec: benchmark.Benchmark, progress: batch.Progress, expected: str) -> int:
    count = evidence.run_pending(spec.work, ollama.infer, ollama.resolve, progress)
    _validate(spec, expected)
    for row in review_study._read_all(spec.review):
        if row.status != "missing":
            continue
        actor, _ = spec.review.slot(row.index)
        if ollama.resolve(actor.label) != actor:
            raise ValueError(f"reviewer changed since freeze: {actor.label}")
        result = review_study._record(spec.review, row.index, ollama.infer)
        count += 1
        progress(row.index + 1, spec.review.size, result.status)
        if result.status == "provider_error":
            raise ProviderError("review retained, check service before resuming untouched assignments")
    return count


def _files(spec: benchmark.Benchmark, state: dict) -> dict[str, bytes]:
    data = guide.build([spec.work.root], spec.review.root)
    page = guide.render(data).encode()
    paths = [spec.work.file(i) for i in range(len(spec.work.design.schedule()))]
    paths.extend(spec.review.path(i) for i in range(spec.review.size))
    partial = {
        "format": "iraa-partial/1",
        "benchmark_sha256": digest(spec.document()),
        "coverage": state["coverage"],
        "interruptions": state["interruptions"],
        "interruption_sha256": state["interruption_sha256"],
        "records_sha256": digest([study._hash(path) for path in paths]),
        "scores_sha256": digest(data),
    }
    return {"partial.json": study._json(partial), "partial.html": page}


def finish(
    spec: benchmark.Benchmark,
    expected: str,
    progress: batch.Progress,
    *,
    offline: bool,
    limit: int | None = None,
    seconds: int | None = None,
) -> dict:
    batch.validate(limit, seconds, collecting=not offline)
    initial = _validate(spec, expected)
    if initial["remaining"] and offline:
        raise ValueError("untouched assignments remain")

    def collect(emit: batch.Progress) -> dict:
        new = _collect(spec, emit, expected) if initial["remaining"] else 0
        state = _validate(spec, expected)
        if state["remaining"]:
            raise ValueError("untouched assignments remain")
        files = _files(spec, state)
        if _validate(spec, expected) != state:
            raise ValueError("evidence changed during partial export")
        if offline:
            for name, content in files.items():
                path = spec.root / name
                if path.is_symlink() or not path.is_file() or path.read_bytes() != content:
                    raise ValueError(f"missing or changed partial export: {name}")
        else:
            study._publish(spec.root, files)
        ungraded = sum(
            count
            for counts in state["coverage"].values()
            for key, count in counts.items()
            if key in ("interrupted", "provider_error")
        )
        return {
            **state,
            "status": "incomplete",
            "new_assignments": new,
            "ungraded": ungraded,
            "partial_sha256": study._hash(spec.root / "partial.json"),
        }

    return batch.run(collect, progress, lambda: _validate(spec, expected), limit=limit, seconds=seconds)
