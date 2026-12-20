"""Randomize three token allowances within one local setting on the same fieldwork examples."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import evidence, plan, study, transfer
from .domain import digest, encode
from .fieldwork import CATALOG
from .protocol import Model, decode
from .results import Outcome, assess, paired, summarize
from .transport import Infer, ProviderError
from .trial import Limits, Trial

_LEVELS = (
    Limits(),
    Limits(per_call=2048),
    Limits(per_call=4096, generated=8192),
)


class BudgetDesign(transfer.FieldDesign):
    def schedule(self) -> list[Trial]:
        if len(self.workers) != 1 or self.limits != Limits():
            raise ValueError("one setting and the standard baseline required")
        trials = [replace(t, limits=limit) for t in super().schedule() for limit in _LEVELS]
        return sorted(trials, key=lambda t: digest(["budget", t.case.id, t.limits.per_call]))


def _document(design: plan.Design, created: str) -> dict:
    manifest = plan._manifest(design, created)
    root = Path(__file__).parent
    modules = ("budget_study", "transfer", "study", "results")
    paths = [root / f"{name}.py" for name in modules] + sorted((root / "fieldwork").glob("*.py"))
    manifest["source"].update(
        {path.relative_to(root).as_posix(): sha256(path.read_bytes()).hexdigest() for path in paths}
    )
    manifest.update(
        format="iraa-budget/1",
        levels=[asdict(level) for level in _LEVELS],
        order_sha256=digest([(t.case.id, asdict(t.limits)) for t in design.schedule()]),
    )
    return {"manifest": manifest, "sha256": digest(manifest)}


def freeze(root: Path, actor: Model, seeds: tuple[int, ...]) -> plan.Plan:
    design = BudgetDesign((actor,), modes=("single",), seeds=seeds, workflows=tuple(CATALOG))
    document = _document(design, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "trials").mkdir(mode=0o700)
    with (root / "budget.json").open("x", encoding="utf-8") as stream:
        stream.write(encode(document) + "\n")
    return plan.Plan(root, design, document["sha256"])


def load(root: Path) -> plan.Plan:
    path = root / "budget.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain budget.json")
    try:
        doc = decode(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("expected a budget study")
        manifest = doc["manifest"]
        design = BudgetDesign.parse(manifest["design"])
        expected = _document(design, manifest["created_utc"])
        if encode(doc) != encode(expected):
            raise ValueError("budget plan, source or cases changed")
        return plan.Plan(root, design, expected["sha256"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed budget plan") from exc


def _changes(baseline: list[Outcome], other: list[Outcome]) -> dict:
    before = {r.record.trial.case.id: r.verified for r in baseline}
    after = {r.record.trial.case.id: r.verified for r in other}
    a, b = paired(baseline), paired(other)
    if before.keys() != after.keys() or a.keys() != b.keys():
        raise ValueError("different case assignments")
    capped = {r.record.trial.case.id for r in baseline if r.record.capture and r.record.capture.usage.lengths}
    recovered = {key for key in before if not before[key] and after[key]}
    return {
        "cases_gained": len(recovered),
        "cases_lost": sum(before[key] and not after[key] for key in before),
        "pairs_gained": sum(not a[key][1] and b[key][1] for key in a),
        "pairs_lost": sum(a[key][1] and not b[key][1] for key in a),
        "baseline_truncated_failures": sum(not before[key] for key in capped),
        "gained_from_truncated": len(recovered & capped),
    }


def _group(rows: list[Outcome]) -> dict:
    workflows = defaultdict(list)
    for row in rows:
        workflows[row.record.trial.case.workflow].append(row)
    return {
        "limits": asdict(rows[0].record.trial.limits),
        "all": summarize(rows),
        "trials_truncated": sum(bool(r.record.capture and r.record.capture.usage.lengths) for r in rows),
        "workflows": {name: summarize(group) for name, group in sorted(workflows.items())},
    }


def analyze(spec: plan.Plan) -> dict:
    if load(spec.root) != spec:
        raise ValueError("budget plan changed since loading")
    rows = [assess(record) for record in evidence.records(spec)]
    groups = {n.per_call: [r for r in rows if r.record.trial.limits == n] for n in _LEVELS}
    ungraded = sum(not row.covered for row in rows)
    return {
        "plan_sha256": spec.sha256,
        "model": asdict(spec.design.workers[0]),
        "planned": len(rows),
        "ungraded": ungraded,
        "coverage": dict(sorted(Counter(r.record.status for r in rows).items())),
        "levels": {str(k): _group(sample) for k, sample in groups.items()},
        "changes": {}
        if ungraded
        else {str(k): _changes(groups[1024], sample) for k, sample in groups.items() if k != 1024},
        "trials": [{"per_call": r.record.trial.limits.per_call, **r.detail()} for r in rows],
    }


def complete(
    spec: plan.Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    *,
    offline: bool = False,
) -> dict:
    if load(spec.root) != spec:
        raise ValueError("budget plan changed since loading")
    initial = list(evidence.records(spec))
    pending = [row for row in initial if row.status == "missing"]
    outputs = [spec.root / name for name in ("results.json", "receipt.json")]
    if pending and (offline or any(p.exists() or p.is_symlink() for p in outputs)):
        raise ValueError("missing trials with offline verification or an existing export")
    if any(row.status == "interrupted" for row in initial):
        raise ValueError("interrupted budget trial, inspect with --report")
    for row in pending:
        actor = row.trial.worker
        if resolve(actor.label) != actor:
            raise ValueError("model identity changed")
        capture = evidence._record(spec, row.index, row.trial, infer)
        progress(row.index + 1, len(initial), capture.stop)
        if capture.stop == "provider_error":
            raise ProviderError("failed trial retained. Check service before resuming")
    data = analyze(spec)
    if {"missing", "interrupted"} & data["coverage"].keys():
        raise ValueError("missing or interrupted trial during export")
    result = study._json(data)
    receipt = {
        "format": "iraa-budget-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": data["planned"],
        "coverage": data["coverage"],
        "ungraded": data["ungraded"],
        "transcripts_sha256": digest([study._hash(spec.file(i)) for i in range(len(initial))]),
        "results_sha256": sha256(result).hexdigest(),
    }
    files = {"results.json": result, "receipt.json": study._json(receipt)}
    if offline:
        for name, contents in files.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != contents:
                raise ValueError(f"changed or missing output: {name}")
    else:
        study._publish(spec.root, files)
    return {**receipt, "new_trials": len(pending)}
