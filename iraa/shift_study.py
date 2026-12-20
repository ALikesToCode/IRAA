"""Evaluate planning and first-error review as separate products on the same local budgets."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import evidence, packets, plan, shift_packets, shifts, study
from .domain import Case, digest, encode
from .protocol import Model, decode
from .results import Outcome, assess, summarize
from .transport import Infer, ProviderError
from .trial import Limits

_ROLES = ("worker", "reviewer")
_LIMITS = Limits(calls=2, generated=4096, per_call=2048)


class ShiftDesign(plan.Design):
    def items(self) -> list[Case]:
        if self.modes != ("single",) or self.repeats != 1 or self.limits != _LIMITS:
            raise ValueError("one submission under the shift limits required")
        if self.workflows or self.split != "evaluation":
            raise ValueError("shift plans require both roles and every contrast")
        # The role distinguishes records and generation seeds. It changes no visible task field.
        return [
            replace(case, workflow=f"{role}-{case.workflow}")
            for seed in self.seeds
            for role in _ROLES
            for case in shifts.cases(seed, role)
        ]


def _document(design: plan.Design, created: str) -> dict:
    manifest = plan._manifest(design, created)
    manifest["format"] = "iraa-shift-study/1"
    for name in ("study", "results", "shifts", "shift_study", "shift_packets", "packets"):
        path = Path(__file__).with_name(f"{name}.py")
        manifest["source"][path.name] = sha256(path.read_bytes()).hexdigest()
    return {"manifest": manifest, "sha256": digest(manifest)}


def freeze(root: Path, actors: tuple[Model, ...], seeds: tuple[int, ...]) -> plan.Plan:
    design = ShiftDesign(actors, ("single",), seeds, limits=_LIMITS)
    document = _document(design, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "trials").mkdir(mode=0o700)
    with (root / "shifts.json").open("x", encoding="utf-8") as stream:
        stream.write(encode(document) + "\n")
    return plan.Plan(root, design, document["sha256"])


def load(root: Path) -> plan.Plan:
    path = root / "shifts.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain shifts.json")
    try:
        data = decode(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("expected a shift plan")
        manifest = data["manifest"]
        design = ShiftDesign.parse(manifest["design"])
        expected = _document(design, manifest["created_utc"])
        if encode(data) != encode(expected):
            raise ValueError("changed shift plan, source or tasks")
        return plan.Plan(root, design, expected["sha256"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed shift plan") from exc


def _product(row: Outcome) -> dict:
    case = row.record.trial.case
    writes = [asdict(e.write) for s in row.submissions for e in s.effects if e.applied]
    return shift_packets._diagnose(packets._item(case, case, "worker"), {"writes": writes})


def analyze(spec: plan.Plan) -> dict:
    if load(spec.root) != spec:
        raise ValueError("shift plan changed since loading")
    rows = [assess(entry) for entry in evidence.records(spec)]
    products = {r.record.index: _product(r) for r in rows if r.covered}
    scores = {}
    for actor in spec.design.workers:
        scores[actor.label] = {}
        for role in _ROLES:
            group = [
                r
                for r in rows
                if r.record.trial.worker == actor and r.record.trial.case.workflow.startswith(role + "-")
            ]
            counts = Counter()
            for r in group:
                if r.covered:
                    counts.update(products[r.record.index])
            scores[actor.label][role] = {
                "outcomes": summarize(group),
                "products": dict(counts) if all(r.covered for r in group) else None,
            }
    return {
        "plan_sha256": spec.sha256,
        "planned": len(rows),
        "ungraded": sum(not r.covered for r in rows),
        "coverage": dict(sorted(Counter(r.record.status for r in rows).items())),
        "models": scores,
        "trials": [{**r.detail(), "product": products.get(r.record.index)} for r in rows],
    }


def _save(spec: plan.Plan, data: dict, offline: bool) -> dict:
    if {"missing", "interrupted"} & data["coverage"].keys():
        raise ValueError("incomplete shift records, inspect with --report")
    result = study._json(data)
    receipt = {
        "format": "iraa-shift-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": data["planned"],
        "coverage": data["coverage"],
        "ungraded": data["ungraded"],
        "transcripts_sha256": digest([study._hash(spec.file(i)) for i in range(data["planned"])]),
        "results_sha256": sha256(result).hexdigest(),
    }
    files = {"results.json": result, "receipt.json": study._json(receipt)}
    if offline:
        for name, contents in files.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != contents:
                raise ValueError(f"changed or missing shift output: {name}")
    else:
        study._publish(spec.root, files)
    return receipt


def complete(
    spec: plan.Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    *,
    offline: bool = False,
) -> dict:
    if load(spec.root) != spec:
        raise ValueError("shift plan changed since loading")
    records = list(evidence.records(spec))
    pending = [row for row in records if row.status == "missing"]
    outputs = [spec.root / name for name in ("results.json", "receipt.json")]
    if pending and (offline or any(p.exists() or p.is_symlink() for p in outputs)):
        raise ValueError("missing shifts with offline verification or an existing export")
    for entry in pending:
        worker = entry.trial.worker
        if resolve(worker.label) != worker:
            raise ValueError("model identity changed")
        capture = evidence._record(spec, entry.index, entry.trial, infer)
        progress(entry.index + 1, len(records), capture.stop)
        if capture.stop == "provider_error":
            raise ProviderError("failed shift retained, check service before resuming")
    return {**_save(spec, analyze(spec), offline), "new_trials": len(pending)}
