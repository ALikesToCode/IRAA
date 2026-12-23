"""Seal and score pairs of mail registers requiring at least two filter changes."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import checked_report, read_object, validate_settings
from .amendment_check import anchors, search
from .amendments import FULL, SHORT, SIZES, amendment
from .cases import greedy, response
from .packets import DISPLAYS, Assignment, _files
from .results import _participant, mark
from .shortcut import recover

FORMAT = "iraa-mail-amendments/1"
_MODULES = (
    "desk",
    "cases",
    "audit",
    "packets",
    "results",
    "shortcut",
    "amendments",
    "amendment_check",
    "revisions",
)


class Revision(Assignment):
    @property
    def name(self) -> str:
        return digest([FORMAT, self.seed, self.size, self.job.signed])[:16] + ".json"


def assignments(seeds: tuple[int, ...]) -> list[Assignment]:
    if len(seeds) != len(SIZES) or any(type(n) is not int for n in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("supply one distinct integer seed per size")
    # Exclude the two orders that would show every signed register in the same half.
    mask = 1 + int(digest([FORMAT, seeds]), 16) % (2 ** len(seeds) - 2)
    halves: list[list[Assignment]] = [[], []]
    for size, seed in enumerate(seeds):
        pair = amendment(seed, size)
        for side, job in enumerate(pair.jobs):
            task = Revision(seed, size, pair.draw, job, pair.plans[side], pair.plans[side ^ 1])
            halves[side ^ ((mask >> size) & 1)].append(task)
    ordered = [task for half in halves for task in sorted(half, key=lambda t: t.name)]
    if len({t.name for t in ordered}) != len(ordered):
        raise ValueError("register file collision")
    return ordered


def _control(task: Assignment) -> dict:
    job = task.job
    fixed = anchors(job)
    proof = search(job, fixed, FULL)
    if proof.filters is None or not SHORT < proof.choices <= FULL:
        raise ValueError("unexpected search result")
    checks = {}
    for name, plan in (
        ("constructed", task.constructed),
        ("independent", proof.filters),
        ("largest_first", greedy(job)),
        ("complements", recover(job).filters),
        ("without_complements", recover(job, complements=False).filters),
        ("opposite_signature", task.opposite),
    ):
        row = mark(job, response(plan))
        if row["status"] != "accepted" or row["verified"] != (name in ("constructed", "independent")):
            raise ValueError("unexpected control result")
        checks[name] = row
    if not checks["opposite_signature"]["preview"]:
        raise ValueError("supplement leaked in preview")
    return {
        "seed": task.seed,
        "size": len(job.schools),
        "draw": task.draw,
        "signed": job.signed,
        "slots": job.slots,
        "eligible": len(job.permitted()),
        "anchors": len(fixed),
        "candidates": proof.candidates,
        "choices": proof.choices,
        "changed": len(job.addition),
        **checks,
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
        *(f"mail_merge/{name}" for name in _MODULES),
    ]
    return {
        "format": FORMAT,
        "seeds": list(seeds),
        "settings": list(settings),
        "assisted": list(assisted),
        "max_displays": DISPLAYS,
        "source": {name: sha256((base / f"{name}.py").read_bytes()).hexdigest() for name in sources},
        "files": [[t.name, sha256(t.job.document()).hexdigest()] for t in tasks],
        "controls": audit(tasks),
    }, tasks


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


def report(root: Path, expected: str) -> dict:
    manifest, tasks = verify(root, expected)
    return {
        "format": "iraa-mail-amendments-results/1",
        "manifest_sha256": expected,
        "seeds": manifest["seeds"],
        "controls": manifest["controls"],
        "pairs": sorted(manifest["seeds"]),
        "settings": {
            label: _participant(root, tasks, label, expected, label in manifest["assisted"])
            for label in manifest["settings"]
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("audit", help="verify the two-change proof and controls")
    create = commands.add_parser("prepare", help="create a new private study")
    for command in (check, create):
        command.add_argument("--seed", action="append", type=int, required=True)
    create.add_argument("root", type=Path)
    create.add_argument("--setting", action="append", required=True)
    create.add_argument("--assisted", action="append", default=[], help="setting allowed to use Python")
    score = commands.add_parser("report", help="check all delivery decisions")
    score.add_argument("root", type=Path)
    score.add_argument("--expect", required=True)
    score.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            result = audit(assignments(tuple(args.seed)))
        elif args.command == "prepare":
            result = prepare(args.root, tuple(args.seed), tuple(args.setting), tuple(args.assisted))
        else:
            result = report(args.root, args.expect)
            if args.check is not None:
                result = checked_report(args.check, result)
    except (TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(encode(result))


if __name__ == "__main__":
    main()
