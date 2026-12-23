"""Package a desk for practicing a printed priority list and replay its original replies."""

from __future__ import annotations

from pathlib import Path

from .. import dispatch_practice as practice
from .cases import assignments
from .mark import mark

DEFAULT = practice.DEFAULT
LIMIT = practice.LIMIT
FORMAT = "iraa-priority-practice/1"


def dataset(seed: int = DEFAULT) -> dict:
    return practice.dataset(FORMAT, seed, assignments(practice.seeds(seed)))


def replay(data: dict, seed: int = DEFAULT) -> dict:
    tasks = assignments(practice.seeds(seed))

    def grade(index: int, raw: bytes) -> dict:
        task = tasks[index]
        return mark(task.day, raw)

    return practice.replay(data, practice.dataset(FORMAT, seed, tasks), grade)


def render(seed: int = DEFAULT) -> str:
    return practice.render(Path(__file__).parent, dataset(seed), ("grade.js", "explore.js"))


def main(argv: list[str] | None = None) -> None:
    practice.run("priority list", render, replay, argv)


if __name__ == "__main__":
    main()
