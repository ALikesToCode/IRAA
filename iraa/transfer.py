"""Hold out fieldwork families and replay rules fitted on an earlier frozen study."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import evidence, plan, policies
from .domain import Case, digest, encode
from .fieldwork import CATALOG, field_cases
from .protocol import Model, decode
from .results import assess
from .transport import Infer, ProviderError

_FORMAT = "iraa-transfer/1"


class FieldDesign(plan.Design):
    def items(self) -> list[Case]:
        if (
            self.modes != ("single",)
            or self.split != "evaluation"
            or self.workflows != tuple(CATALOG)
            or self.repeats != 1
        ):
            raise ValueError("transfer studies use all fieldwork families once in single mode")
        return [case for seed in self.seeds for case in field_cases(seed)]


@dataclass(frozen=True)
class Transfer(plan.Plan):
    training: dict
    choices: policies.Choices


def _document(design: plan.Design, training: dict, created: str) -> dict:
    if set(training) != {"study", "observations", "cells"}:
        raise ValueError("invalid training record")
    for field in ("study", "observations"):
        value = training[field]
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError(f"invalid training {field} digest")
    if set(training["cells"]) != {worker.label for worker in design.workers}:
        raise ValueError("training and evaluation workers differ")
    choices = policies.choose(training["cells"])
    # Keep the original replay format immutable. Pin the extension and its analysis separately.
    manifest = plan._manifest(design, created)
    base = Path(__file__).parent
    modules = ("transfer", "policies", "comparison", "results", "report")
    paths = [base / f"{name}.py" for name in modules] + sorted((base / "fieldwork").glob("*.py"))
    manifest["source"].update(
        {path.relative_to(base).as_posix(): sha256(path.read_bytes()).hexdigest() for path in paths}
    )
    manifest.update(format=_FORMAT, training=training, choices=choices)
    return {"manifest": manifest, "sha256": digest(manifest)}


def freeze(root: Path, original: plan.Plan, seeds: tuple[int, ...]) -> Transfer:
    if plan.load(original.root) != original:
        raise ValueError("training plan changed")
    training = policies.training(original)
    design = FieldDesign(
        original.design.workers,
        modes=("single",),
        seeds=seeds,
        workflows=tuple(CATALOG),
        limits=original.design.limits,
    )
    document = _document(design, training, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "trials").mkdir(mode=0o700)
    with (root / "transfer.json").open("x", encoding="utf-8") as stream:
        stream.write(encode(document) + "\n")
    return Transfer(root, design, document["sha256"], training, document["manifest"]["choices"])


def load(root: Path) -> plan.Plan:
    marker = root / "transfer.json"
    if not marker.exists():
        return plan.load(root)
    if marker.is_symlink() or (root / "plan.json").exists():
        raise ValueError("ambiguous study source")
    try:
        doc = decode(marker.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or "manifest" not in doc:
            raise ValueError("missing transfer manifest")
        manifest = doc["manifest"]
        design = FieldDesign.parse(manifest["design"])
        training = manifest["training"]
        expected = _document(design, training, manifest["created_utc"])
        if encode(doc) != encode(expected):
            raise ValueError("changed transfer plan, checks, task, source or selection")
        return Transfer(root, design, expected["sha256"], training, manifest["choices"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed transfer plan") from exc


def check_training(study: plan.Plan, original: plan.Plan) -> dict:
    """Verify the source of the frozen choices when the original evidence is available."""
    if not isinstance(study, Transfer) or load(study.root) != study:
        raise ValueError("expected a frozen transfer study")
    if plan.load(original.root) != original or original.sha256 != study.training["study"]:
        raise ValueError("wrong training study")
    if (
        original.design.workers != study.design.workers
        or original.design.limits != study.design.limits
        or encode(policies.training(original)) != encode(study.training)
    ):
        raise ValueError("training evidence, workers or limits changed")
    return {
        "transfer_sha256": study.sha256,
        "training_sha256": original.sha256,
        "observations_sha256": study.training["observations"],
        "choices": study.choices,
    }


def run_pending(
    study: plan.Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    limit: int | None = None,
) -> int:
    if not isinstance(study, Transfer):
        return evidence.run_pending(study, infer, resolve, progress, limit)
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    if load(study.root) != study:
        raise ValueError("transfer plan changed since loading")
    # The v1 scheduler verifies a core manifest. Reuse its create-only recorder and
    # replay every existing reservation before appending any held-out observation.
    pending = [r for r in evidence.records(study) if r.status == "missing"]
    total = len(study.design.schedule())
    count = 0
    for record in pending[:limit]:
        worker = record.trial.worker
        if resolve(worker.label) != worker:
            raise ValueError(f"model changed since freeze: {worker.label}")
        capture = evidence._record(study, record.index, record.trial, infer)
        count += 1
        progress(record.index + 1, total, capture.stop)
        if capture.stop == "provider_error":
            raise ProviderError("provider failed. Keep the reservation and check service before resuming")
    return count


def analyze(study: Transfer) -> dict:
    rows = [assess(record) for record in evidence.records(study)]
    return {
        "training_plan_sha256": study.training["study"],
        "training_observations_sha256": study.training["observations"],
        **policies.evaluate(rows, study.choices),
    }
