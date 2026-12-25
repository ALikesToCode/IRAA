"""Two releases of the same desk, each with ten modes and three buttons."""

from __future__ import annotations

from dataclasses import dataclass

KEYS = "ABC"
SIZE = 10
LIMIT = 16
HOME = (1 << SIZE) | 1
ALL = (1 << (2 * SIZE)) - 1


@dataclass(frozen=True)
class Sheet:
    # Each column maps the combined 20 modes to the next mode on that release.
    columns: tuple[tuple[int, ...], ...]

    def __post_init__(self) -> None:
        if len(self.columns) != len(KEYS):
            raise ValueError("three buttons required")
        for column in self.columns:
            if len(column) != SIZE * 2 or any(
                type(t) is not int or t // SIZE != s // SIZE for s, t in enumerate(column)
            ):
                raise ValueError("each button must stay on the same release")
