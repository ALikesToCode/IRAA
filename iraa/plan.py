"""Precommit the denominator, model identities, case hashes, budgets and trial order."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from .controls import check
from .domain import Mode, digest, encode
from .protocol import Model, decode
from .trial import ROUNDS, Limits, Trial
from .workflows import cases

FORMAT = "iraa/1"
CORE = (
    "domain",
    "environment",
    "controls",
    "grading",
    "protocol",
    "transport",
    "trial",
    "ollama",
    "plan",
    "evidence",
)


def source_hashes() -> dict[str, str]:
    base = Path(__file__).parent
    paths = [base / f"{name}.py" for name in CORE] + list((base / "workflows").glob("*.py"))
    return {
        path.relative_to(base).as_posix(): sha256(path.read_bytes()).hexdigest() for path in sorted(paths)
    }


@dataclass(frozen=True)
class Design:
    workers: tuple[Model, ...]
    modes: tuple[Mode, ...] = ("single", "repair", "restart", "team")
    seeds: tuple[int, ...] = (7,)
    repeats: int = 1
    split: str = "evaluation"
    workflows: tuple[str, ...] = ()
    limits: Limits = field(default_factory=Limits)
    reviewer: Model | None = None

    def __post_init__(self) -> None:
        for options in (self.workers, self.modes, self.seeds):
            if not options or len(set(options)) != len(options):
                raise ValueError("choose unique, nonempty workers, modes and seeds")
        if len({model.label for model in self.workers}) != len(self.workers):
            raise ValueError("ambiguous model labels")
        if not set(self.modes) <= ROUNDS.keys() or (self.reviewer and "team" not in self.modes):
            raise ValueError("invalid mode or unused reviewer")
        if type(self.repeats) is not int or self.repeats not in range(1, 101):
            raise ValueError("choose 1 through 100 replicates")
        if len(self.seeds) > 100 or len(self.workers) > 100:
            raise ValueError("too many workers or seeds")

    def items(self):
        return [case for seed in self.seeds for case in cases(seed, self.split, self.workflows)]

    def schedule(self) -> list[Trial]:
        items = self.items()
        if len(items) * len(self.modes) * len(self.workers) * self.repeats > 100_000:
            raise ValueError("split plans over 100,000 trials into smaller studies")
        # One model in memory at a time. Randomize case and mode order identically within each block.
        order = sorted(
            ((c, m, r) for c in items for m in self.modes for r in range(1, self.repeats + 1)),
            key=lambda row: digest(["order", row[0].id, row[1], row[2]]),
        )
        return [
            Trial(c, model, m, r, self.limits, (self.reviewer or model) if m == "team" else None)
            for model in self.workers
            for c, m, r in order
        ]

    @classmethod
    def parse(cls, data: dict) -> Design:
        return cls(
            tuple(Model(**row) for row in data["workers"]),
            tuple(data["modes"]),
            tuple(data["seeds"]),
            data["repeats"],
            data["split"],
            tuple(data["workflows"]),
            Limits(**data["limits"]),
            Model(**data["reviewer"]) if data["reviewer"] is not None else None,
        )


def _manifest(design: Design, created: str) -> dict:
    datetime.fromisoformat(created)
    items = design.items()
    schedule = design.schedule()
    return {
        "format": FORMAT,
        "created_utc": created,
        "design": asdict(design),
        "source": source_hashes(),
        "calibration": check(items),
        "tasks": {c.id: c.signature for c in items},
        "planned": len(schedule),
        "order_sha256": digest([(x.worker.label, x.case.id, x.mode, x.replicate) for x in schedule]),
        "human_interventions": 0,
        "external_fee_usd": 0,
    }


@dataclass(frozen=True)
class Plan:
    root: Path
    design: Design
    sha256: str

    def file(self, index: int) -> Path:
        return self.root / "trials" / f"{index:06d}.jsonl"


def freeze(root: Path, design: Design) -> Plan:
    manifest = _manifest(design, datetime.now(UTC).isoformat())
    fingerprint = digest(manifest)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "trials").mkdir(mode=0o700)
    with (root / "plan.json").open("x", encoding="utf-8") as stream:
        json.dump({"manifest": manifest, "sha256": fingerprint}, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return Plan(root, design, fingerprint)


def load(root: Path) -> Plan:
    try:
        document = decode((root / "plan.json").read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise TypeError("missing manifest")
        manifest = document["manifest"]
        design = Design.parse(manifest["design"])
        expected = _manifest(design, manifest["created_utc"])
        fingerprint = digest(expected)
        if encode(document) != encode({"manifest": expected, "sha256": fingerprint}):
            raise ValueError("plan, task, source or calibration changed")
        return Plan(root, design, fingerprint)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed plan") from exc
