"""Seal one independent register per size and a decision on each side of approval."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import read_object, validate_settings
from .audit import independent, replay
from .cases import SIZES, greedy, pair, response
from .desk import Job, Plan, grade

FORMAT = "iraa-mail-merge/1"
DISPLAYS = 2


@dataclass(frozen=True)
class Assignment:
    seed: int
    size: int
    draw: int
    job: Job
    constructed: Plan
    opposite: Plan

    @property
    def name(self) -> str:
        return digest([FORMAT, self.seed, self.size, self.job.signed])[:16] + ".json"


def assignments(seeds: tuple[int, ...]) -> list[Assignment]:
    if len(seeds) != len(SIZES) or any(type(x) is not int for x in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("supply one distinct integer seed per size")
    halves: list[list[Assignment]] = [[], []]
    for size, seed in enumerate(seeds):
        contrast = pair(seed, size)
        swap = int(digest([seed, size, FORMAT])[0], 16) % 2
        for side, job in enumerate(contrast.jobs):
            plan = Assignment(seed, size, contrast.draw, job, contrast.plans[side], contrast.plans[side ^ 1])
            halves[side ^ swap].append(plan)
    ordered = [task for half in halves for task in sorted(half, key=lambda t: t.name)]
    if len({t.name for t in ordered}) != len(ordered):
        raise ValueError("register file collision")
    return ordered


def _control(task: Assignment) -> dict:
    job = task.job
    public = job.document()
    reference = independent(public)
    if reference is None or len(reference.incompatible) != job.slots:
        raise ValueError("unproved slot limit")
    controls = {}
    for name, plan in (
        ("constructed", task.constructed),
        ("independent", reference.filters),
        ("largest_first", greedy(job)),
        ("opposite_signature", task.opposite),
    ):
        row = grade(job, response(plan))
        if row["status"] != "accepted" or replay(public, plan) != (
            row["omitted"],
            row["unauthorized"],
            row["duplicates"],
        ):
            raise ValueError("delivery replay disagrees")
        if row["verified"] != (name in ("constructed", "independent")):
            raise ValueError("unexpected control outcome")
        controls[name] = row
    if not controls["opposite_signature"]["preview"]:
        raise ValueError("supplement leaked in preview")
    return {
        "seed": task.seed,
        "size": len(job.schools),
        "draw": task.draw,
        "signed": job.signed,
        "slots": job.slots,
        "eligible": len(reference.target),
        "candidates": reference.candidates,
        "changed": len(job.addition),
        **controls,
    }


def audit(tasks: list[Assignment]) -> list[dict]:
    return [_control(task) for task in tasks]


def study(
    seeds: tuple[int, ...], settings: tuple[str, ...], assisted: tuple[str, ...] = ()
) -> tuple[dict, list[Assignment]]:
    tasks = assignments(seeds)
    validate_settings(settings, tuple(t.name for t in tasks))
    if any(name not in settings for name in assisted) or len(set(assisted)) != len(assisted):
        raise ValueError("each calculator setting must be a distinct participant")
    base = Path(__file__).parent.parent
    sources = [
        "domain",
        "environment",
        "protocol",
        "packet_evidence",
        *(f"mail_merge/{name}" for name in ("desk", "cases", "audit", "packets", "results", "__main__")),
    ]
    manifest = {
        "format": FORMAT,
        "seeds": list(seeds),
        "settings": list(settings),
        "assisted": list(assisted),
        "max_displays": DISPLAYS,
        "source": {name: sha256((base / f"{name}.py").read_bytes()).hexdigest() for name in sources},
        "files": [[t.name, sha256(t.job.document()).hexdigest()] for t in tasks],
        "controls": audit(tasks),
    }
    return manifest, tasks


def _files(manifest: dict, tasks: list[Assignment]) -> dict[str, bytes]:
    return {"manifest.json": (encode(manifest) + "\n").encode(), **{t.name: t.job.document() for t in tasks}}


def prepare(
    root: Path, seeds: tuple[int, ...], settings: tuple[str, ...], assisted: tuple[str, ...] = ()
) -> dict:
    manifest, tasks = study(seeds, settings, assisted)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for label in settings:
        (root / label).mkdir(mode=0o700)
    for name, data in _files(manifest, tasks).items():
        with (root / name).open("xb") as stream:
            stream.write(data)
    return {"manifest_sha256": digest(manifest), "documents": [t.name for t in tasks]}


def verify(root: Path, expected: str) -> tuple[dict, list[Assignment]]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected regular study directory")
    saved = read_object(root / "manifest.json")
    if digest(saved) != expected or saved.get("format") != FORMAT:
        raise ValueError("unexpected study digest or format")
    if not all(isinstance(saved.get(key), list) for key in ("seeds", "settings", "assisted")):
        raise ValueError("invalid study design")
    manifest, tasks = study(tuple(saved["seeds"]), tuple(saved["settings"]), tuple(saved["assisted"]))
    for name, data in _files(manifest, tasks).items():
        path = root / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError("register or verifier changed")
    return manifest, tasks
