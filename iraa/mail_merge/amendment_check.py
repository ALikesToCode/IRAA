"""Find a lower bound off the amended row, then solve the two delivery problems independently."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from .audit import _bits, _filters
from .desk import Job, Plan


def _masks(job: Job) -> list[int]:
    return [sum(1 << job.programs.index(p) for p in codes) for codes in job.register]


def anchors(job: Job) -> tuple[int, ...]:
    """Select incompatible enrollments outside the supplement school, breaking ties by code."""
    rows = _masks(job)
    n = len(rows)
    cells = [i * n + j for i, row in enumerate(rows) if job.schools[i] != job.school for j in _bits(row)]
    conflict = {}
    for u in cells:
        i, j = divmod(u, n)
        conflict[u] = sum(
            1 << v for v in cells if not rows[i] & (1 << (v % n)) or not rows[v // n] & (1 << j)
        )
    pool = sum(1 << cell for cell in cells)
    chosen = []
    while pool and len(chosen) < job.slots:
        best = max(_bits(pool), key=lambda cell: (pool & conflict[cell]).bit_count())
        chosen.append(best)
        pool &= conflict[best]
    return tuple(chosen)


def requires_two_changes(job: Job, fixed: tuple[int, ...]) -> bool:
    """Check the claimed lower bound and rule out serving both additions with one new filter."""
    if len(job.addition) != 2 or len(set(job.addition)) != 2 or len(fixed) != job.slots:
        return False
    if any(type(index) is not int for index in fixed) or job.school not in job.schools:
        return False
    add = set(job.addition)
    if not add <= set(job.programs) or any(add <= set(row) for row in job.register):
        return False
    if add.intersection(job.register[job.schools.index(job.school)]):
        return False
    n = len(job.schools)
    cells = [divmod(index, n) for index in fixed]
    for i, j in cells:
        if not 0 <= i < n or job.schools[i] == job.school or job.programs[j] not in job.register[i]:
            return False
    return all(
        job.programs[k] not in job.register[i] or job.programs[j] not in job.register[h]
        for (i, j), (h, k) in combinations(cells, 2)
    )


@dataclass(frozen=True)
class Search:
    candidates: int
    choices: int
    filters: Plan | None


def _choose(groups: list[int], needed: int, limit: int) -> tuple[list[int] | None, int]:
    by_cell = {i: 0 for i in _bits(needed)}
    for j, group in enumerate(groups):
        for i in _bits(group):
            by_cell[i] |= 1 << j

    # Try the largest fitting filter at the most constrained uncovered cell.
    # Cache intersections only for filters actually visited.
    conflicts: dict[int, int] = {}
    stack = [(needed, (1 << len(groups)) - 1, [])]
    steps = 0
    while stack:
        left, available, path = stack.pop()
        if not left:
            return path, steps
        options = min((by_cell[i] & available for i in _bits(left)), key=int.bit_count)
        if not options:
            continue
        if steps >= limit:
            break
        steps += 1
        first = options & -options
        j = first.bit_length() - 1
        if first != options:
            stack.append((left, available ^ first, path))
        if j not in conflicts:
            mask = 0
            for i in _bits(groups[j]):
                mask |= by_cell[i]
            conflicts[j] = mask
        stack.append((left ^ groups[j], available & ~conflicts[j], [*path, j]))
    return None, steps


def search(job: Job, fixed: tuple[int, ...], limit: int) -> Search:
    """Every filter must take one anchor. Stop after trying the stated number of choices."""
    if not requires_two_changes(job, fixed):
        raise ValueError("the register needs a valid lower bound outside the amended school")
    if type(limit) is not int or limit < 0:
        raise ValueError("expected a nonnegative choice budget")
    rows = _masks(job)
    n = len(rows)
    if job.signed:
        rows[job.schools.index(job.school)] |= sum(1 << job.programs.index(p) for p in job.addition)
    needed = sum(row << (i * n) for i, row in enumerate(rows))
    marks = sum(1 << t for t in fixed)
    rectangles = {}
    for x, y in _filters(rows):
        active = sum(y << (i * n) for i in _bits(x))
        if active & marks:
            rectangles[active] = (x, y)
    groups = sorted(rectangles, key=lambda z: (-z.bit_count(), z))
    picks, steps = _choose(groups, needed, limit)
    if picks is None:
        return Search(len(groups), steps, None)
    plan = []
    for j in picks:
        x, y = rectangles[groups[j]]
        plan.append(("".join(job.schools[i] for i in _bits(x)), "".join(job.programs[k] for k in _bits(y))))
    return Search(len(groups), steps, tuple(plan))
