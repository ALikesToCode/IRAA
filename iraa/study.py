"""Run a frozen study to completion and save a reproducible offline report."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import transfer
from .dashboard import render
from .domain import digest
from .evidence import records
from .plan import Plan
from .protocol import Model
from .report import report
from .transport import Infer

_REPORTS = ("results.json", "overview.html", "compact.html", "receipt.json")


def analyze(study: Plan, *, details: bool = False) -> dict:
    data = report(study, details=details)
    if isinstance(study, transfer.Transfer):
        data["transfer"] = transfer.analyze(study)
    return data


def _json(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def _hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _outputs(plan: Plan, data: dict) -> tuple[dict[str, bytes], dict]:
    files = {
        "results.json": _json(data),
        "overview.html": render(data).encode(),
        "compact.html": render(data, compact=True).encode(),
    }
    receipt = {
        "format": "iraa-receipt/1",
        "plan_sha256": plan.sha256,
        "planned": data["planned"],
        "coverage": data["coverage"],
        "transcripts_sha256": digest([_hash(plan.file(i)) for i in range(data["planned"])]),
        "files": {name: sha256(content).hexdigest() for name, content in files.items()},
    }
    files["receipt.json"] = _json(receipt)
    return files, receipt


def _publish(root: Path, files: dict[str, bytes]) -> None:
    # A crash may leave some complete files. Accept only byte-identical prior exports.
    missing = []
    for name, content in files.items():
        path = root / name
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.read_bytes() != content)):
            raise ValueError(f"existing output differs, preserved {path}")
        if not path.exists():
            missing.append(name)
    with TemporaryDirectory(dir=root) as tmp:
        for name in missing:
            staged = Path(tmp) / name
            staged.write_bytes(files[name])
            os.link(staged, root / name)


def complete(
    plan: Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    *,
    offline: bool = False,
) -> dict:
    """Replay existing reservations before requesting anything. Missing evidence stays visible."""
    if transfer.load(plan.root) != plan:
        raise ValueError("plan changed since loading")
    pending = sum(r.status == "missing" for r in records(plan))
    existing = [plan.root / name for name in _REPORTS]
    count = 0
    if pending:
        if offline or any(p.exists() or p.is_symlink() for p in existing):
            raise ValueError(f"{pending} trials missing, refusing to run or replace an existing export")
        count = transfer.run_pending(plan, infer, resolve, progress)
    data = analyze(plan, details=True)
    if data["coverage"].get("missing"):
        raise ValueError("cannot export a study with unstarted trials")
    if data["coverage"].get("interrupted"):
        raise ValueError("interrupted or active reservations, inspect partial evidence with report")
    files, receipt = _outputs(plan, data)
    if offline:
        for name, content in files.items():
            path = plan.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != content:
                raise ValueError(f"missing or changed output: {name}")
    else:
        _publish(plan.root, files)
    coverage = data["coverage"]
    covered = coverage.get("finished", 0) + coverage.get("budget", 0)
    return {
        **receipt,
        "new_trials": count,
        "ungraded": data["planned"] - covered,
        "dashboard": str(plan.root / "overview.html"),
    }
