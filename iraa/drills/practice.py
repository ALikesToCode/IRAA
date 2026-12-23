"""Build the offline rehearsal desk and replay exported first answers."""

from __future__ import annotations

from pathlib import Path

from .. import dispatch_practice as practice
from .cases import assignments
from .task import mark

FORMAT = "iraa-drills-practice/1"


def dataset(seed: int = practice.DEFAULT) -> dict:
    return practice.dataset(FORMAT, seed, assignments(practice.seeds(seed)))


def replay(data: dict, seed: int = practice.DEFAULT) -> dict:
    tasks = assignments(practice.seeds(seed))
    sample = practice.dataset(FORMAT, seed, tasks)
    return practice.replay(data, sample, lambda i, raw: mark(tasks[i].day, raw))


def render(seed: int = practice.DEFAULT) -> str:
    return practice.render(Path(__file__).parent, dataset(seed), ("../priority/grade.js", "checklist.js"))


def main(argv: list[str] | None = None) -> None:
    practice.run("rehearsal", render, replay, argv)


if __name__ == "__main__":
    main()
