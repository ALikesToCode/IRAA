"""Seal the two desk views and verify both from their published text."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from random import Random

from ..domain import digest, encode
from ..packet_evidence import read_object, validate_settings
from .archive import ARMS, pages
from .audit import inspect
from .cases import EDITS, SIZES, pair
from .desk import Notice, Register, recall, replay
from .desk import prepare as resolve
from .mark import mark, shortcuts

FORMAT = "iraa-recall/1"
DISPLAYS = 2
SUFFIX = "-sheets"


@dataclass(frozen=True)
class Case:
    seed: int
    size: str
    edit: str
    draw: int
    side: int
    book: Register

    def view(self, arm: str) -> tuple[bytes, ...]:
        return pages(self.book, arm)

    def target(self) -> Notice:
        return recall(resolve(self.book), self.book.withdrawn)


def cases(seeds: tuple[int, ...]) -> list[Case]:
    if not 1 <= len(seeds) <= 4 or any(type(n) is not int for n in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("expected one to four distinct integer seeds")
    halves: list[list[Case]] = [[], []]
    rng = Random("recall/" + digest(list(seeds)))
    for i, seed in enumerate(seeds):
        for j, size in enumerate(SIZES):
            edit = EDITS[(i + j) % 2]
            group = pair(seed, size, edit)
            flip = rng.randrange(2)
            for side, book in enumerate((group.original, group.revised)):
                halves[side ^ flip].append(Case(seed, size, edit, group.draw, side, book))
    for half in halves:
        rng.shuffle(half)
    return halves[0] + halves[1]


@lru_cache(maxsize=64)
def control(task: Case) -> dict:
    book = task.book
    left, right = (inspect(task.view(arm)) for arm in ARMS)
    target = task.target()
    if left != right or target != left.notices or not mark(target, encode(target).encode())["verified"]:
        raise ValueError("recall tables or score disagree")
    for s in resolve(book):
        name = s.run.name
        moves = [(t.name, t.day, t.source, t.destination, t.copies) for t in s.tickets]
        if (
            left.parts[name] != s.drawings
            or left.moves[name] != moves
            or left.rejected[name] != list(replay(s).rejected)
        ):
            raise ValueError("history mismatch")
    return {
        "seed": task.seed,
        "size": task.size,
        "edit": task.edit,
        "draw": task.draw,
        "side": task.side,
        "runs": len(book.runs),
        "layout_rows": len(book.layouts),
        "ticket_rows": len(book.tickets),
        "rejected": sum(len(left.rejected[r]) for r in target),
        "affected": len(target),
        "lines": sum(map(len, target.values())),
        "copies": sum(sum(s.values()) for s in target.values()),
        "shortcuts": {k: mark(target, encode(v).encode()) for k, v in shortcuts(book).items()},
    }


def _folder(parts: tuple[bytes, ...]) -> tuple[str, list[str]]:
    codes = [sha256(page).hexdigest() for page in parts]
    return digest(codes)[:16], codes


def study(seeds: tuple[int, ...], participants: tuple[str, ...]) -> tuple[dict, list[Case]]:
    tasks = cases(seeds)
    files = {arm: [_folder(t.view(arm)) for t in tasks] for arm in ARMS}
    reserved = tuple(name for entries in files.values() for name, _ in entries)
    if len(set(reserved)) != len(reserved):
        raise ValueError("duplicate recall documents")
    labels = {p + suffix: arm for suffix, arm in zip(("", SUFFIX), ARMS, strict=True) for p in participants}
    if len(labels) != 2 * len(participants) or any(p.lower().endswith(SUFFIX) for p in participants):
        raise ValueError("duplicate participant or reserved suffix")
    validate_settings(tuple(labels), reserved)
    base = Path(__file__).parent.parent
    source = [
        "domain",
        "protocol",
        "packet_evidence",
        *(
            f"recall/{n}"
            for n in ("desk", "archive", "audit", "cases", "mark", "packets", "results", "__main__")
        ),
    ]
    return {
        "format": FORMAT,
        "seeds": list(seeds),
        "participants": list(participants),
        "settings": labels,
        "max_displays_per_page": DISPLAYS,
        "source": {n: sha256((base / f"{n}.py").read_bytes()).hexdigest() for n in source},
        "files": files,
        "controls": [control(t) for t in tasks],
    }, tasks


def _documents(manifest: dict, tasks: list[Case]):
    for arm, entries in manifest["files"].items():
        for task, (dirname, _) in zip(tasks, entries, strict=True):
            yield dirname, task.view(arm)


def prepare(root: Path, seeds: tuple[int, ...], participants: tuple[str, ...]) -> dict:
    manifest, tasks = study(seeds, participants)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for label in manifest["settings"]:
        (root / label).mkdir(mode=0o700)
    for dirname, raw in _documents(manifest, tasks):
        folder = root / dirname
        folder.mkdir(mode=0o700)
        for i, body in enumerate(raw, 1):
            with (folder / f"{i:02}.txt").open("xb") as f:
                f.write(body)
    with (root / "manifest.json").open("xb") as stream:
        stream.write((encode(manifest) + "\n").encode())
    return {
        "manifest_sha256": digest(manifest),
        "documents": {k: [[name, len(p)] for name, p in v] for k, v in manifest["files"].items()},
    }


def verify(root: Path, expected: str) -> tuple[dict, list[Case]]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected regular directory")
    saved = read_object(root / "manifest.json")
    if digest(saved) != expected or saved.get("format") != FORMAT:
        raise ValueError("unexpected recall seal or format")
    manifest, tasks = study(tuple(saved["seeds"]), tuple(saved["participants"]))
    if (
        digest(manifest) != expected
        or (root / "manifest.json").read_bytes() != (encode(manifest) + "\n").encode()
    ):
        raise ValueError("changed recall manifest or source")
    for dirname, parts in _documents(manifest, tasks):
        folder = root / dirname
        if folder.is_symlink() or not folder.is_dir() or len(list(folder.iterdir())) != len(parts):
            raise ValueError("changed page set")
        for i, body in enumerate(parts, 1):
            p = folder / f"{i:02}.txt"
            if p.is_symlink() or not p.is_file() or p.read_bytes() != body:
                raise ValueError("changed recall page")
    return manifest, tasks
