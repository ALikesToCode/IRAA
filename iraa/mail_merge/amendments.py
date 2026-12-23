"""Construct mail amendments which cannot be applied by extending one filter."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from functools import lru_cache
from itertools import chain, combinations
from random import Random
from string import ascii_lowercase, ascii_uppercase

from .amendment_check import anchors, requires_two_changes, search
from .audit import replay
from .cases import Pair, greedy, response
from .desk import Job, Plan, grade
from .shortcut import recover

SIZES = ((9, 13), (11, 17), (13, 21))
SHORT = 128
FULL = 16384


def _menus(rng: Random, slots: int, n: int) -> tuple[set[int], set[int], list[set[int]]] | None:
    # Pair the original programs two ways. The two new programs go to opposite groups.
    width = rng.randint(4, min(n // 2, 7))
    base = set(range(width))
    left = set(range(rng.randint(2, width - 2)))
    other = set(rng.sample(range(width), rng.randint(1, width - 1)))
    if other in (left, base - left):
        return None
    added = {width, width + 1}
    menus = [left, base - left, other | {width}, (base - other) | {width + 1}]
    rest = [set() for _ in range(slots - 4)]
    for code in range(width, n):
        copies = 1 if code in added else rng.choice((1, 2, 2, 2, 2, 2, 2, 2, 2, 3))
        for group in rng.sample(rest, copies):
            group.add(code)
    for group in rest:
        if added <= group:
            return None
        minimum = rng.choice((2, 2, 3, 3, 4))
        while len(group) < minimum:
            group.add(
                rng.choice([k for k in range(n) if k not in group and (k not in added or not group & added)])
            )
    menus.extend(rest)
    if len({frozenset(m) for m in menus}) != slots:
        return None
    membership = {tuple(i for i, m in enumerate(menus) if k in m) for k in range(n)}
    if len(membership) < n or {len(indices) for indices in membership} == {2}:
        return None
    return base, added, menus


def _options(menus: list[set[int]], base: set[int], added: set[int]) -> dict[frozenset[int], tuple[int, ...]]:
    choices = {}
    for r in range(1, 5):
        for selected in combinations(range(len(menus)), r):
            offered = frozenset[int]().union(*(menus[i] for i in selected))
            if offered == base or added <= offered or not 2 <= len(offered) <= 11:
                continue
            if sum(len(menus[i]) for i in selected) == len(offered):
                choices[offered] = selected
    return choices


def _diverse(groups: list[tuple[int, ...]], slots: int) -> bool:
    usage = Counter(chain.from_iterable(groups))
    if len(usage) != slots or sum(usage[i] < 2 for i in range(2, slots)) > 3:
        return False
    degrees = [len(row) for row in groups]
    return degrees.count(1) <= 2 and max(degrees) > 2


def _assemble(
    rng: Random,
    draw: int,
    rows: list[frozenset[int]],
    groups: list[tuple[int, ...]],
    menus: list[set[int]],
    base: set[int],
    added: set[int],
) -> Pair | None:
    slots, n = len(menus), len(rows) + 1
    position = rng.randrange(n)
    codes = rng.sample(ascii_lowercase[:n], n)

    def encode_row(row: set[int] | frozenset[int]) -> str:
        return "".join(sorted(codes[k] for k in row))

    rows.insert(position, frozenset(base))
    job = Job(tuple(map(encode_row, rows)), ascii_uppercase[position], encode_row(added), False, slots, ())
    if not requires_two_changes(job, anchors(job)):
        return None
    plans = []
    for assigned in ((0, 1), (2, 3)):
        current = groups[:position] + [assigned] + groups[position:]
        plan: Plan = tuple(
            ("".join(s for s, g in zip(job.schools, current, strict=True) if i in g), encode_row(menu))
            for i, menu in enumerate(menus)
        )
        plans.append(plan)
    preview = []
    for school, programs in zip(job.schools, job.register, strict=True):
        unused = [
            p for p in job.programs if p not in programs and (school != job.school or p not in job.addition)
        ]
        preview.extend((school + rng.choice(programs), school + rng.choice(unused)))
    job = replace(job, preview=tuple(preview))
    return Pair(draw, (job, replace(job, signed=True)), (plans[0], plans[1]))


def _proposal(rng: Random, slots: int, n: int, draw: int) -> Pair | None:
    spec = _menus(rng, slots, n)
    if spec is None:
        return None
    base, added, menus = spec
    options = _options(menus, base, added)
    if len(options) < n - 1:
        return None
    for _ in range(40):
        rows = rng.sample(list(options), n - 1)
        groups = [options[row] for row in rows]
        if not _diverse(groups, slots):
            continue
        columns = {tuple(i for i, row in enumerate(rows) if k in row) for k in range(n)}
        if len(columns) != n or max(map(len, columns)) > 10:
            continue
        result = _assemble(rng, draw, rows, groups, menus, base, added)
        if result is not None:
            return result
    return None


def _screen(job: Job, plan: Plan) -> bool:
    if not grade(job, response(plan))["verified"] or replay(job.document(), plan) != (0, 0, 0):
        raise AssertionError("invalid constructed mail filters")
    check = search(job, anchors(job), FULL)
    if check.filters is None or check.choices <= SHORT:
        return False
    if not grade(job, response(check.filters))["verified"] or replay(job.document(), check.filters) != (
        0,
        0,
        0,
    ):
        raise AssertionError("the independent mailing plan did not replay")
    if not grade(job, response(greedy(job)))["omitted"]:
        return False
    return all(
        not grade(job, response(recover(job, complements=flag).filters))["verified"] for flag in (True, False)
    )


@lru_cache(maxsize=64, typed=True)
def amendment(seed: int, size: int) -> Pair:
    if type(seed) is not int or type(size) is not int or not 0 <= size < len(SIZES):
        raise ValueError("expected an integer seed and a known size")
    rng = Random(f"mail-amendment:{seed}:{size}")
    for draw in range(1, 50001):
        proposal = _proposal(rng, *SIZES[size], draw)
        if proposal and all(
            _screen(job, plan) for job, plan in zip(proposal.jobs, proposal.plans, strict=True)
        ):
            return proposal
    raise ValueError("no certified mail amendment in the allotted draws")
