"""Find an independent solution and a lower bound using the public register alone."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from ..protocol import decode
from .desk import Plan


@dataclass(frozen=True)
class Checked:
    target: frozenset[str]
    incompatible: tuple[str, ...]
    filters: Plan
    candidates: int


def _bits(mask: int) -> Iterator[int]:
    while mask:
        yield (mask & -mask).bit_length() - 1
        mask &= mask - 1


def _filters(rows: list[int]) -> Iterator[tuple[int, int]]:
    """Try every subset of schools and every nonempty subset of their common programs."""

    def extend(first: int, schools: int, common: int) -> Iterator[tuple[int, int]]:
        for i in range(first, len(rows)):
            both = common & rows[i]
            if not both:
                continue
            group = schools | (1 << i)
            subset = both
            while subset:
                yield group, subset
                subset = (subset - 1) & both
            yield from extend(i + 1, group, both)

    yield from extend(0, 0, (1 << len(rows)) - 1)


def _bound(rows: list[int], allowed: int, limit: int) -> tuple[int, ...] | None:
    # Two enrollments can share a filter only if both other corners are also permitted.
    n = len(rows)
    neighbors = {}
    for i in _bits(allowed):
        school, program = divmod(i, n)
        neighbors[i] = sum(
            1 << j
            for j in _bits(allowed)
            if not rows[school] & (1 << (j % n)) or not rows[j // n] & (1 << program)
        )

    def search(todo: int, need: int) -> tuple[int, ...] | None:
        if not need:
            return ()
        if todo.bit_count() < need:
            return None
        for i in sorted(_bits(todo), key=lambda x: -(todo & neighbors[x]).bit_count()):
            todo ^= 1 << i
            rest = search(todo & neighbors[i], need - 1)
            if rest is not None:
                return (i, *rest)
        return None

    return search(allowed, limit)


def _partition(allowed: int, groups: list[int]) -> tuple[int, ...] | None:
    covers = {i: 0 for i in _bits(allowed)}
    for j, group in enumerate(groups):
        for i in _bits(group):
            covers[i] |= 1 << j

    def solve(todo: int, remaining: int) -> tuple[int, ...] | None:
        if not todo:
            return ()
        choices = min((covers[i] & remaining for i in _bits(todo)), key=int.bit_count)
        for j in _bits(choices):
            free = remaining
            for i in _bits(groups[j]):
                free &= ~covers[i]
            rest = solve(todo ^ groups[j], free)
            if rest is not None:
                return (j, *rest)
        return None

    return solve(allowed, (1 << len(groups)) - 1)


def _document(public: bytes) -> dict:
    task = decode(public.decode())
    if not isinstance(task, dict):
        raise TypeError("expected a mail merge register")
    return task


def independent(public: bytes) -> Checked | None:
    """Return None when this construction cannot prove the stated limit tight."""
    task = _document(public)
    schools, programs = task["schools"], task["programs"]
    n = len(schools)
    memo = task["supplement"]
    rows = []
    codes = [s + p for s in schools for p in programs]
    for s in schools:
        invitations = task["register"][s]
        if memo["signed"] and s == memo["school"]:
            invitations += memo["programs"]
        rows.append(sum(1 << j for j, p in enumerate(programs) if p in invitations))
    allowed = sum(row << (i * n) for i, row in enumerate(rows))
    anchors = _bound(rows, allowed, task["slots"])
    if not anchors:
        return None
    # At the lower bound every filter has to contain one of these cells.
    fixed = sum(1 << i for i in anchors)
    shapes = {}
    count = 0
    for x, y in _filters(rows):
        count += 1
        group = sum(y << (i * n) for i in _bits(x))
        if group & fixed:
            shapes[group] = (x, y)
    groups = sorted(shapes, key=lambda g: -g.bit_count())
    indices = _partition(allowed, groups)
    if indices is None:
        return None
    chosen = tuple(
        ("".join(schools[i] for i in _bits(x)), "".join(programs[i] for i in _bits(y)))
        for j in indices
        for x, y in [shapes[groups[j]]]
    )
    return Checked(
        frozenset(codes[i] for i in _bits(allowed)), tuple(codes[i] for i in anchors), chosen, count
    )


def replay(public: bytes, rules: Plan) -> tuple[int, int, int]:
    """Apply filters one at a time to each possible new enrollment."""
    task = _document(public)
    memo = task["supplement"]
    omitted = unauthorized = duplicates = 0
    for school, programs in task["register"].items():
        for code in task["programs"]:
            copies = sum(school in ss and code in pp for ss, pp in rules)
            invited = code in programs or (
                memo["signed"] and memo["school"] == school and code in memo["programs"]
            )
            if not invited:
                unauthorized += copies
            elif copies == 0:
                omitted += 1
            else:
                duplicates += copies - 1
    return omitted, unauthorized, duplicates
