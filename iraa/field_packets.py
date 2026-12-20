"""A second packet set with its own manifest and the original scoring contract."""

from __future__ import annotations

from hashlib import sha256
from itertools import batched
from pathlib import Path

from . import packets
from .controls import check
from .domain import digest, encode
from .fieldwork import field_cases
from .plan import source_hashes
from .protocol import decode

FORMAT = "iraa-field-packet/1"


def source() -> dict[str, str]:
    base = Path(__file__).parent
    paths = [Path(__file__), base / "packets.py", *sorted((base / "fieldwork").glob("*.py"))]
    return source_hashes() | {
        path.relative_to(base).as_posix(): sha256(path.read_bytes()).hexdigest() for path in paths
    }


def decks(seed: int, role: str) -> list[list[packets.Item]]:
    if role not in ("worker", "reviewer"):
        raise ValueError("unknown role")
    groups = sorted(batched(field_cases(seed), 2), key=lambda pair: digest([seed, role, pair[0].workflow]))
    result = [[], []]
    for i, pair in enumerate(groups):
        choice = int(digest([FORMAT, "proposal", seed, pair[0].workflow]), 16) % 2
        # Reuse the pinned v1 observation and scoring functions. Changing that module would
        # invalidate previously collected packet evidence.
        items = [packets._item(case, pair[choice], role) for case in pair]
        if role == "reviewer":
            if {item.correct for item in items} != {True, False}:
                raise ValueError("proposed work must discriminate between the two cases")
            items.sort(key=lambda item: item.correct is True)
        for j, item in enumerate(items):
            result[(i + j) % 2].append(item)
    if len({i.key for deck in result for i in deck}) != 2 * len(groups):
        raise ValueError("duplicate item")
    return result


def _documents(seed: int, role: str) -> dict:
    sets = decks(seed, role)
    exercises = {
        f"packet-{i}.json": {
            "instructions": packets._INSTRUCTIONS[role],
            "items": {item.key: item.public for item in deck},
        }
        for i, deck in enumerate(sets, 1)
    }
    manifest = {
        "format": FORMAT,
        "role": role,
        "seed": seed,
        "source": source(),
        "cases": {item.key: item.case.signature for deck in sets for item in deck},
        "checks": check(field_cases(seed)),
        "files": {name: digest(data) for name, data in exercises.items()},
    }
    return {**exercises, "manifest.json": manifest}


def prepare(folder: Path, seed: int, role: str) -> dict:
    files = _documents(seed, role)
    manifest = files["manifest.json"]
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    for name, data in files.items():
        with (folder / name).open("x", encoding="utf-8") as handle:
            handle.write(encode(data) + "\n")
    return {
        "manifest_sha256": digest(manifest),
        "assigned": len(manifest["cases"]),
        "role": role,
        "folder": str(folder),
    }


def score(folder: Path, paths: list[Path], label: str) -> dict:
    manifest = decode((folder / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not {"format", "seed", "role"} <= set(manifest):
        raise ValueError("invalid packet manifest")
    if manifest.get("format") != FORMAT:
        return packets.score(folder, paths, label)
    if not label.strip() or len(paths) != 2:
        raise ValueError("supply a nonempty participant label and both response documents")
    seed, role = manifest["seed"], manifest["role"]
    for name, expected in _documents(seed, role).items():
        if encode(decode((folder / name).read_text(encoding="utf-8"))) != encode(expected):
            raise ValueError(f"changed field packet or verifier: {name}")
    rows = []
    hashes = []
    for deck, path in zip(decks(seed, role), paths, strict=True):
        answer = decode(path.read_text(encoding="utf-8"))
        hashes.append(digest(answer))
        rows.extend(packets._evaluate(deck, answer, role))
    return {
        "format": FORMAT,
        "participant_label": label,
        "manifest_sha256": digest(manifest),
        "role": role,
        "seed": seed,
        "response_sha256": hashes,
        "totals": packets._totals(rows, role),
        "skills": {
            key: packets._totals([r for r in rows if r["skill"] == key], role)
            for key in sorted({r["skill"] for r in rows})
        },
        "items": rows,
    }
