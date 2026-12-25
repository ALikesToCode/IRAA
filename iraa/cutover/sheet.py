"""Every service has three possible desks. A desk serves many rows at once."""

from __future__ import annotations

from dataclasses import dataclass

DESKS = "ABCDEFGHIJKLMNO"
TARGET = "ABCDEFGHIJK"
GOAL = (1 << len(TARGET)) - 1
STEPS = 23
ROWS = 40
BITS = tuple(1 << i for i in range(len(DESKS)))
STATES = 1 << len(DESKS)


def names(mask: int) -> str:
    return "".join(d for d, b in zip(DESKS, BITS, strict=True) if b & mask)


@dataclass(frozen=True)
class Duty:
    old: int
    new: int

    def covered(self, state: int) -> bool:
        return bool((~state & self.old) | (state & self.new))

    def valid(self) -> bool:
        return (
            all(type(x) is int and 0 < x < STATES for x in (self.old, self.new))
            and self.old & self.new == 0
            and (self.old | self.new).bit_count() == 3
            and self.covered(GOAL)
        )


@dataclass(frozen=True)
class Sheet:
    duties: tuple[Duty, ...]

    def __post_init__(self) -> None:
        if len(set(self.duties)) != ROWS or len(self.duties) != ROWS:
            raise ValueError("expected forty distinct services")
        if not all(d.valid() for d in self.duties):
            raise ValueError("each row needs three different desks and cover at both ends")

    def gaps(self, state: int) -> set[int]:
        return {i for i, duty in enumerate(self.duties, 1) if not duty.covered(state)}
