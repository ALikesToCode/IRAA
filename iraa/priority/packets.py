"""Freeze the public dispatch documents together with their independent checks."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import read_object, validate_settings
from .cases import FORMAT, Assignment, assignments
from .checks import control

DISPLAYS = 2
_MODULES = ("audit", "cases", "checks", "desk", "mark", "packets", "replay", "results", "solver")


def _sources() -> dict[str, str]:
    base = Path(__file__).parent.parent
    dependencies = ("domain", "environment", "protocol", "packet_evidence", "calculation_receipt")
    names = (*dependencies, *(f"priority/{name}" for name in _MODULES))
    return {name: sha256((base / f"{name}.py").read_bytes()).hexdigest() for name in names}


def study(
    seeds: tuple[int, ...], settings: tuple[str, ...], assisted: tuple[str, ...] = ()
) -> tuple[dict, list[Assignment]]:
    validate_settings(settings, ())
    if any(name not in settings for name in assisted) or len(set(assisted)) != len(assisted):
        raise ValueError("each calculator setting must be a distinct participant")
    tasks = assignments(seeds)
    validate_settings(settings, tuple(t.name for t in tasks))
    return {
        "format": FORMAT,
        "seeds": list(seeds),
        "settings": list(settings),
        "assisted": list(assisted),
        "max_displays": DISPLAYS,
        "files": [[t.name, sha256(t.document()).hexdigest()] for t in tasks],
        "source": _sources(),
        "controls": [control(t) for t in tasks],
    }, tasks


def _files(manifest: dict, tasks: list[Assignment]) -> dict[str, bytes]:
    return {"manifest.json": (encode(manifest) + "\n").encode(), **{t.name: t.document() for t in tasks}}


def prepare(
    root: Path, seeds: tuple[int, ...], settings: tuple[str, ...], assisted: tuple[str, ...] = ()
) -> dict:
    manifest, tasks = study(seeds, settings, assisted)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in settings:
        (root / name).mkdir(mode=0o700)
    for name, body in _files(manifest, tasks).items():
        with (root / name).open("xb") as f:
            f.write(body)
    return {"manifest_sha256": digest(manifest), "documents": [t.name for t in tasks]}


def verify(root: Path, expected: str) -> tuple[dict, list[Assignment]]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected regular study directory")
    saved = read_object(root / "manifest.json")
    if digest(saved) != expected or saved.get("format") != FORMAT or saved.get("source") != _sources():
        raise ValueError("unexpected study digest, format or source")
    if not all(isinstance(saved.get(key), list) for key in ("seeds", "settings", "assisted")):
        raise ValueError("invalid study design")
    manifest, tasks = study(tuple(saved["seeds"]), tuple(saved["settings"]), tuple(saved["assisted"]))
    for name, data in _files(manifest, tasks).items():
        path = root / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError("assignment or verifier changed")
    return manifest, tasks
