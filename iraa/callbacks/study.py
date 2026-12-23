"""Seal four pairs of callback visits and check the actual files presented to participants."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import read_object
from .trial import FORMAT, Visit, fingerprints, fixtures, instruction

MODELS = {
    "astra": ("gpt-6.3-astra", "reasoningEffort", "high"),
    "opusmax": ("claude-opus-5-6", "effort", "max"),
    "opus": ("claude-opus-5-6", "effort", "high"),
    "sonnet": ("claude-sonnet-5-6", "effort", "high"),
    "neon": ("gemini-4-neon", "thought_level", "high"),
    "helium": ("gemini-helium", "thought_level", "high"),
}
SETTINGS = (*MODELS, *(name + "-py" for name in MODELS))


def sources() -> dict[str, str]:
    base = Path(__file__).parent.parent
    core = ("domain", "environment", "packet_evidence", "protocol")
    modules = (
        "audit",
        "cases",
        "desk",
        "development",
        "grade",
        "replay",
        "results",
        "search",
        "study",
        "trial",
    )
    return {
        name: sha256((base / f"{name}.py").read_bytes()).hexdigest()
        for name in (*core, *(f"callbacks/{m}" for m in modules))
    }


def _design(keys: tuple[int, ...], steps: tuple[int, ...] | None) -> tuple[dict, list[Visit]]:
    visits, checks = fixtures(keys, steps)
    return {
        "format": FORMAT,
        "source": sources(),
        "keys": list(keys),
        "controls": checks,
        "settings": list(SETTINGS),
        "files": [{v.folder: fingerprints(v)} for v in visits],
        "instructions": [instruction("ASSIGNED", flag) for flag in (False, True)],
    }, visits


def _bytes(manifest: dict) -> bytes:
    return (encode(manifest) + "\n").encode()


def prepare(root: Path, keys: tuple[int, ...]) -> dict:
    if root.exists() or root.is_symlink():
        raise FileExistsError("choose an unused directory")
    manifest, visits = _design(keys, None)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in SETTINGS:
        (root / name).mkdir(mode=0o700)
    for v in visits:
        directory = root / v.folder
        directory.mkdir(mode=0o700)
        for filename, body in v.files().items():
            with (directory / filename).open("xb") as f:
                f.write(body)
    with (root / "manifest.json").open("xb") as f:
        f.write(_bytes(manifest))
    return {"manifest_sha256": digest(manifest), "commitment": digest({"keys": keys})}


def verify(root: Path, expected: str, *, redraw: bool = False) -> list[Visit]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected a regular study directory")
    path = root / "manifest.json"
    saved = read_object(path)
    if digest(saved) != expected or saved.get("format") != FORMAT or saved.get("source") != sources():
        raise ValueError("study digest, format or source changed")
    steps = None if redraw else tuple(c["step"] for c in saved["controls"])
    manifest, visits = _design(tuple(saved["keys"]), steps)
    if _bytes(manifest) != path.read_bytes():
        raise ValueError("study design changed")
    for name in (*SETTINGS, *(v.folder for v in visits)):
        if not (root / name).is_dir() or (root / name).is_symlink():
            raise ValueError("missing or replaced study folder")
    for v in visits:
        folder = root / v.folder
        files = v.files()
        if {f.name for f in folder.iterdir()} != set(files):
            raise ValueError("unexpected files at the desk")
        for name, body in files.items():
            item = folder / name
            if item.is_symlink() or not item.is_file() or item.read_bytes() != body:
                raise ValueError("a callback file changed")
    return visits
