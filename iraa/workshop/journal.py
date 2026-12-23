"""Append one observation per command. Rebuild the world from the entire transcript."""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path

from ..domain import digest, encode
from ..packet_evidence import read_object
from .coverage import District
from .desk import LIMIT, Desk
from .world import Job

FORMAT = "iraa-workshop-trace/1"


def launcher() -> str:
    # The private script keeps shell commands the same from any working directory.
    base = Path(__file__).resolve().parents[2]
    return (
        "import sys\nfrom pathlib import Path\n"
        f"sys.path.insert(0, {str(base)!r})\n"
        "from iraa.workshop.journal import dispatch\n"
        "dispatch(Path(__file__).resolve().parent, sys.argv[1:])\n"
    )


def write(path: Path, record: dict) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(encode(record) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def create(folder: Path, job: Job) -> None:
    folder.mkdir(mode=0o700)
    write(folder / "task.json", header(folder.name, job))
    with (folder / "desk.py").open("x", encoding="utf-8", newline="\n") as script:
        script.write(launcher())


def header(key: str, job: Job) -> dict:
    return {"format": FORMAT, "run": key, "job": asdict(job)}


def _load(record: dict) -> Job:
    data = record["job"]
    area = data["area"]
    district = District(
        tuple(area["students"]),
        tuple(area["fees"]),
        tuple((s, n, vote) for s, n, vote in area["approvals"]),
        tuple((name, tuple(rows)) for name, rows in area["buses"]),
        area["reserve"],
        area["teams"],
        area["budget"],
    )
    return Job(district, data["issue"], data["first"], data["revised"], data["outcome"])


def _apply(desk: Desk, index: int, previous: str, words: list[str]) -> dict:
    if index == 0:
        if words != ["start"]:
            raise ValueError("begin with start")
        response = {"brief": desk.brief}
    else:
        response = desk.step(words)
    return {"index": index, "previous": previous, "command": words, "response": response}


def replay(folder: Path, expected: Job | None = None) -> tuple[Desk, str, int]:
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("expected a regular run directory")
    task = read_object(folder / "task.json")
    job = expected or _load(task)
    previous = digest(header(folder.name, job))
    if digest(task) != previous:
        raise ValueError("changed job or session")
    desk = Desk(job)
    files = sorted(folder.glob("step-*"))
    if len(files) > LIMIT + 2:
        raise ValueError("too many recorded commands")
    for index, path in enumerate(files):
        if path.name != f"step-{index:02}.json":
            raise ValueError("missing or unexpected observation")
        row = read_object(path)
        reference = _apply(desk, index, previous, row["command"])
        if encode(row) != encode(reference):
            raise ValueError("recorded observation does not replay")
        previous = digest(row)
    return desk, previous, len(files)


def submit(folder: Path, words: list[str]) -> dict:
    desk, previous, index = replay(folder)
    if index >= LIMIT + 2:
        raise ValueError("run ended at the command limit")
    record = _apply(desk, index, previous, words)
    # Exclusive creation also prevents two simultaneous requests sharing a step number.
    write(folder / f"step-{index:02}.json", record)
    return record["response"]


def dispatch(folder: Path, words: list[str]) -> None:
    try:
        response = submit(folder, words)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f"desk error: {exc}") from exc
    print(response["brief"] if "brief" in response else encode(response))
