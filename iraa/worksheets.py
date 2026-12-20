"""A matched test of mechanical calculations supplied with ordinary work requests."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from itertools import permutations
from pathlib import Path

from . import budget_study, evidence, plan, study
from .controls import check
from .domain import Case, digest, encode
from .protocol import Model, decode
from .results import Outcome, assess, summarize
from .transport import Infer, ProviderError
from .trial import Limits, Trial

_SETS = ("receipt", "errands")
SEEDS = (800, 801, 802, 805, 806, 810)


def calculate(family: str, facts: dict) -> dict:
    """Calculate intermediate values without inspecting the bill or testing any route constraint."""
    if family == "receipt":

        def food(shared: int) -> str:
            cents, hundredths = divmod((facts["meal"] + shared) * 84, 100)
            return f"{cents}.{hundredths:02d}"

        return {
            "units": "Unrounded food cents after discount and tax, excluding drink. One share includes the meal and one third of the starter.",
            "whole_food": food(facts["starter"]),
            "one_share_food": food(facts["starter"] // 3),
        }
    if family != "errands":
        raise ValueError("unknown worksheet")
    table = {}
    travel = facts["travel_minutes_from_to"]
    for order in permutations("ABC"):
        clock, previous = 0, "H"
        row = {}
        for target in (*order, "H"):
            clock += travel[previous][target] + (0 if target == "H" else 5)
            row[target] = clock
            previous = target
        table["".join(order)] = row
    return table


def _assist(case: Case) -> Case:
    table = calculate(case.workflow, case.facts)
    if case.workflow == "errands":
        table = {"finish_at_shop_and_return_home_minutes_by_order": table}
    return replace(case, facts={**case.facts, "worksheet": table})


class WorksheetDesign(plan.Design):
    def schedule(self) -> list[Trial]:
        if self.workflows != _SETS or self.modes != ("single",) or self.repeats != 1:
            raise ValueError("worksheet study requires both families and one submission")
        if self.limits != Limits() or self.split != "evaluation":
            raise ValueError("worksheet study requires standard evaluation limits")
        rows = [replace(t, case=c) for t in super().schedule() for c in (t.case, _assist(t.case))]
        order = {m: i for i, m in enumerate(self.workers)}
        return sorted(rows, key=lambda t: (order[t.worker], digest(["sheet", t.case.signature])))


def _document(design: plan.Design, created: str) -> dict:
    manifest = plan._manifest(design, created)
    for module in ("worksheets", "results", "budget_study", "study"):
        path = Path(__file__).with_name(module + ".py")
        manifest["source"][path.name] = sha256(path.read_bytes()).hexdigest()
    assisted = [_assist(c) for c in design.items()]
    manifest.update(
        format="iraa-worksheets/1",
        assisted_tasks={c.id: c.signature for c in assisted},
        assisted_calibration=check(assisted),
        order_sha256=digest([(t.worker.label, t.case.signature) for t in design.schedule()]),
    )
    return {"manifest": manifest, "sha256": digest(manifest)}


def freeze(root: Path, actors: tuple[Model, ...], seeds: tuple[int, ...]) -> plan.Plan:
    design = WorksheetDesign(actors, ("single",), seeds, workflows=_SETS)
    doc = _document(design, datetime.now(UTC).isoformat())
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "trials").mkdir(mode=0o700)
    with (root / "worksheets.json").open("x", encoding="utf-8") as stream:
        stream.write(encode(doc) + "\n")
    return plan.Plan(root, design, doc["sha256"])


def load(root: Path) -> plan.Plan:
    path = root / "worksheets.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected plain worksheets.json")
    try:
        doc = decode(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("expected a worksheet plan")
        manifest = doc["manifest"]
        design = WorksheetDesign.parse(manifest["design"])
        expected = _document(design, manifest["created_utc"])
        if encode(doc) != encode(expected):
            raise ValueError("worksheet source, plan or tasks changed")
        return plan.Plan(root, design, expected["sha256"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed worksheet plan") from exc


def _assisted(row: Outcome) -> bool:
    return "worksheet" in row.record.trial.case.facts


def _scores(sample: list[Outcome], complete: bool) -> dict:
    plain = [r for r in sample if not _assisted(r)]
    extra = [r for r in sample if _assisted(r)]
    return {
        "original": summarize(plain),
        "worksheet": summarize(extra),
        "changes": budget_study._changes(plain, extra) if complete else None,
    }


def analyze(spec: plan.Plan) -> dict:
    if load(spec.root) != spec:
        raise ValueError("worksheet plan changed since loading")
    rows = [assess(r) for r in evidence.records(spec)]
    ungraded = sum(not r.covered for r in rows)
    groups = {}
    for actor in spec.design.workers:
        own = [r for r in rows if r.record.trial.worker == actor]
        groups[actor.label] = {
            family: _scores([r for r in own if r.record.trial.case.workflow == family], not ungraded)
            for family in _SETS
        }
    return {
        "plan_sha256": spec.sha256,
        "planned": len(rows),
        "ungraded": ungraded,
        "coverage": dict(sorted(Counter(r.record.status for r in rows).items())),
        "models": groups,
        "trials": [{**row.detail(), "worksheet": _assisted(row)} for row in rows],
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
        raise ValueError("worksheet plan changed since loading")
    records = list(evidence.records(spec))
    pending = [r for r in records if r.status == "missing"]
    if any(r.status == "interrupted" for r in records):
        raise ValueError("interrupted worksheet assignment, inspect with --report")
    outputs = [spec.root / name for name in ("results.json", "receipt.json")]
    if pending and (offline or any(p.exists() or p.is_symlink() for p in outputs)):
        raise ValueError("missing trials during verification or after export")
    for row in pending:
        actor = row.trial.worker
        if resolve(actor.label) != actor:
            raise ValueError("model changed since freeze")
        capture = evidence._record(spec, row.index, row.trial, infer)
        progress(row.index + 1, len(records), capture.stop)
        if capture.stop == "provider_error":
            raise ProviderError("failed assignment retained, check service before resuming")
    data = analyze(spec)
    if {"missing", "interrupted"} & data["coverage"].keys():
        raise ValueError("missing or interrupted worksheet evidence during export")
    result = study._json(data)
    receipt = {
        "format": "iraa-worksheets-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": len(records),
        "coverage": data["coverage"],
        "ungraded": data["ungraded"],
        "transcripts_sha256": digest([study._hash(spec.file(i)) for i in range(len(records))]),
        "results_sha256": sha256(result).hexdigest(),
    }
    files = {"results.json": result, "receipt.json": study._json(receipt)}
    if offline:
        for name, contents in files.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != contents:
                raise ValueError(f"missing or changed worksheet output: {name}")
    else:
        study._publish(spec.root, files)
    return {**receipt, "new_trials": len(pending)}
