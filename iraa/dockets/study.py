"""Freeze the journal design and collect only untouched worker assignments."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from itertools import batched
from pathlib import Path

from .. import evidence, plan, study
from ..domain import Case, digest, encode
from ..protocol import Model, decode
from ..results import assess
from ..transport import Infer, ProviderError
from ..trial import Limits, Trial
from . import FAMILIES, VIEWS, samples
from .scores import score

LIMITS = Limits(calls=2, generated=4096, elapsed_ms=180_000, per_call=2048)
_MARKER = "journal.json"


@dataclass(frozen=True)
class Design(plan.Design):
    size: int = 96

    def items(self) -> list[Case]:
        if (
            self.modes != ("single",)
            or self.limits != LIMITS
            or self.split != "evaluation"
            or self.repeats != 1
            or not self.workflows
            or len(set(self.workflows)) != len(self.workflows)
            or len(self.seeds) > 6
        ):
            raise ValueError("expected one submission per journal view and up to six seeds")
        return [
            c for seed in self.seeds for family in self.workflows for c in samples(family, seed, self.size)
        ]

    def schedule(self) -> list[Trial]:
        return sorted(
            super().schedule(),
            key=lambda t: digest(["journal-order/1", t.worker.label, t.case.id]),
        )


@dataclass(frozen=True)
class Study(plan.Plan):
    design: Design


def _document(design: Design, created: str) -> dict:
    manifest = plan._manifest(design, created)
    base = Path(__file__).resolve().parent.parent
    paths = [base / (name + ".py") for name in ("study", "results", "comparison", "grant", "grant_budget")]
    for folder in ("dockets", "fieldwork"):
        paths.extend((base / folder).glob("*.py"))
    manifest["source"].update(
        {path.relative_to(base).as_posix(): sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}
    )
    manifest.update(format="iraa-journal/1", views=VIEWS, external_fee_usd=None)
    return {"manifest": manifest, "sha256": digest(manifest)}


def freeze(
    root: Path,
    actors: tuple[Model, ...],
    seeds: tuple[int, ...],
    size: int,
    families: tuple[str, ...] = tuple(FAMILIES),
) -> Study:
    design = Design(actors, ("single",), seeds, workflows=families, limits=LIMITS, size=size)
    doc = _document(design, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "trials").mkdir(mode=0o700)
    with (root / _MARKER).open("x", encoding="utf-8") as stream:
        stream.write(encode(doc) + "\n")
    return Study(root, design, doc["sha256"])


def load(root: Path) -> Study:
    path = root / _MARKER
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain journal manifest")
    try:
        data = decode(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("expected a journal study")
        manifest = data["manifest"]
        settings = manifest["design"]
        design = Design(
            tuple(Model(**row) for row in settings["workers"]),
            ("single",),
            tuple(settings["seeds"]),
            workflows=tuple(settings["workflows"]),
            limits=LIMITS,
            size=settings["size"],
        )
        expected = _document(design, manifest["created_utc"])
        if encode(data) != encode(expected):
            raise ValueError("journal source, cases or plan changed")
        return Study(root, design, expected["sha256"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed journal plan") from exc


def analyze(spec: Study) -> dict:
    if load(spec.root) != spec:
        raise ValueError("journal study changed since loading")
    rows = [assess(r) for r in evidence.records(spec)]
    return {
        "plan_sha256": spec.sha256,
        "coverage": dict(Counter(r.record.status for r in rows)),
        "planned": len(rows),
        "ungraded": sum(not r.covered for r in rows),
        "models": score(rows),
        "trials": [r.detail() for r in rows],
    }


def _publish(spec: Study, data: dict, offline: bool) -> dict:
    if {"interrupted", "missing"} & data["coverage"].keys():
        raise ValueError("unsealed journal assignments cannot be exported")
    raw = study._json(data)
    receipt = {
        "format": "iraa-journal-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": data["planned"],
        "coverage": data["coverage"],
        "ungraded": data["ungraded"],
        "transcripts_sha256": digest([study._hash(spec.file(i)) for i in range(data["planned"])]),
        "results_sha256": sha256(raw).hexdigest(),
    }
    exports = {"results.json": raw, "receipt.json": study._json(receipt)}
    if offline:
        for name, content in exports.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != content:
                raise ValueError("changed or missing journal export")
    else:
        study._publish(spec.root, exports)
    return receipt


def complete(
    spec: Study,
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
        raise ValueError("use one through four workers and a positive assignment limit")
    if load(spec.root) != spec:
        raise ValueError("journal study changed since loading")
    existing = list(evidence.records(spec))
    if any(r.status == "interrupted" for r in existing):
        raise ValueError("interrupted or active reservation, preserve it and inspect with --report")
    pending = [r for r in existing if r.status == "missing"]
    outputs = [spec.root / name for name in ("results.json", "receipt.json")]
    if pending and (offline or any(path.exists() or path.is_symlink() for path in outputs)):
        raise ValueError("missing assignments during verification or after export")

    def perform(row: evidence.Record) -> str:
        actor = row.trial.worker
        if resolve(actor.label) != actor:
            raise ValueError("worker differs from frozen model")
        return evidence._record(spec, row.index, row.trial, infer).stop

    started = 0
    # Do not queue future batches. Finish concurrent assignments before reporting a failure.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for batch in batched(pending[:limit], workers):
            statuses = list(pool.map(perform, batch))
            for status in statuses:
                started += 1
                progress(len(existing) - len(pending) + started, len(existing), status)
            if "provider_error" in statuses:
                raise ProviderError("provider error retained, inspect the service before continuing")
    if started < len(pending):
        return {"planned": len(existing), "new_trials": started, "remaining": len(pending) - started}
    return {**_publish(spec, analyze(spec), offline), "new_trials": started}
