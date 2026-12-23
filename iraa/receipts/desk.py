"""Reconcile a stalled dispatch from exact counts and possibly delayed records."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from string import ascii_lowercase, ascii_uppercase


def _valid(group: str, alphabet: str) -> bool:
    return type(group) is str and set(group) <= set(alphabet) and len(group) == len(set(group))


@dataclass(frozen=True)
class Desk:
    schools: str
    totals: tuple[tuple[str, int], ...]
    pages: tuple[tuple[str, int], ...]
    current: str = ""

    def __post_init__(self) -> None:
        if not _valid(self.schools, ascii_uppercase) or not 1 <= len(self.schools) <= 12:
            raise ValueError("expected 1 to 12 distinct schools")
        if not self.totals or self.totals[0][0] != self.schools:
            raise ValueError("expected a batch total")
        for group, count in self.totals:
            if (
                not group
                or not _valid(group, self.schools)
                or type(count) is not int
                or not 0 <= count <= len(group)
            ):
                raise ValueError("invalid dispatch count")
        if not 1 <= len(self.pages) <= 16 or not _valid(self.current, self.codes):
            raise ValueError("invalid page count or current page")
        for group, cost in self.pages:
            if not group or not _valid(group, self.schools) or type(cost) is not int or cost <= 0:
                raise ValueError("invalid page or price")

    @property
    def codes(self) -> str:
        return ascii_lowercase[: len(self.pages)]

    def histories(self) -> list[str]:
        return [
            "".join(delivered)
            for delivered in combinations(self.schools, self.totals[0][1])
            if all(len(set(delivered).intersection(group)) == n for group, n in self.totals[1:])
        ]

    def cost(self, request: str) -> int:
        if not _valid(request, self.codes):
            raise ValueError("invalid or repeated request")
        return sum(price for code, (_, price) in zip(self.codes, self.pages, strict=True) if code in request)


def readings(desk: Desk, request: str, delivered: str) -> set[tuple[str, ...]]:
    """Generate literal displays, including every possible delay on one uncertified page."""
    desk.cost(request)
    if not _valid(delivered, desk.schools):
        raise ValueError("invalid delivery list")
    visible = tuple("".join(s for s in desk.pages[desk.codes.index(c)][0] if s in delivered) for c in request)
    outcomes = {visible}
    for i, code in enumerate(request):
        if code in desk.current:
            continue
        for n in range(len(visible[i])):
            for partial in combinations(visible[i], n):
                outcomes.add((*visible[:i], "".join(partial), *visible[i + 1 :]))
    return outcomes


def conflicts(desk: Desk, request: str) -> set[tuple[str, str]]:
    """Two histories with the same displays require opposite decisions for some school."""
    seen: dict[tuple[str, ...], list[str]] = {}
    pairs = set()
    histories = desk.histories()
    if not histories:
        raise ValueError("counts have no possible history")
    for delivered in histories:
        for display in readings(desk, request, delivered):
            earlier = seen.setdefault(display, [])
            pairs.update((other, delivered) for other in earlier)
            earlier.append(delivered)
    return pairs
