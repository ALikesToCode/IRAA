"""Check the workshop sample a second way, by joining two sorted half rosters."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations, combinations_with_replacement, product
from math import comb

from .attendance import Archive, Evidence, Notice, replay
from .attendance_cases import CONTRASTS, EDITS, PICKS, SEEDS, WIDTHS, Claim, contrast


def _read(facts: dict) -> Evidence:
    ids = []
    totals = {}
    for metric in facts["metrics"]:
        by_date = {}
        for number, edition, issued, source, field, value in facts["notices"]:
            if (field, edition, source) != (metric, facts["edition"], "office") or issued > facts["cutoff"]:
                continue
            if issued in by_date:
                raise ValueError("tied issue times")
            by_date[issued] = (number, value)
        number, value = by_date[max(by_date)]
        ids.append(str(number))
        if value != "-":
            totals[metric] = int(value)
    return Evidence(",".join(ids), totals)


def independent(workshops: str, size: int, counts: dict[str, int]) -> Counter[int]:
    """Count every multiset exactly once, ordered by size and then workshop letters."""
    masks = [set(c) for n in range(len(workshops) + 1) for c in combinations(workshops, n)]
    # One base-(size + 1) digit per published constraint. Even a full roster
    # cannot overflow a digit, so a sum matches iff it matches in every column.
    weights = {key: (size + 1) ** i for i, key in enumerate(counts)}
    target = sum(weights[key] * n for key, n in counts.items())
    points = [sum(w for key, w in weights.items() if set(key) <= mask) for mask in masks]
    repeats = [int(len(mask) > 1) for mask in masks]
    split = size // 2
    first: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for start in combinations_with_replacement(range(len(masks)), split):
        first[sum(map(points.__getitem__, start))].append(
            (start[-1] if start else -1, sum(map(repeats.__getitem__, start)))
        )
    possible = Counter()
    for end in combinations_with_replacement(range(len(masks)), size - split):
        needed = target - sum(map(points.__getitem__, end))
        if needed in first:
            for last, count in first[needed]:
                if not end or last <= end[0]:
                    possible[count + sum(map(repeats.__getitem__, end))] += 1
    return possible


def _check(claim: Claim) -> int:
    a = claim.archive
    ids = {row.number for row in a.notices}
    if len(ids) != len(a.notices) or len(set(a.metrics)) != len(a.metrics):
        raise ValueError("duplicate notice or metric")
    selected = _read(a.facts())
    if selected != claim.evidence or len(selected.counts) != len(a.metrics) - 1:
        raise ValueError("wrong source or withdrawal")
    counts = independent(a.workshops, a.population, selected.counts)
    b = claim.limits
    if not counts or (min(counts), max(counts), sum(counts.values())) != (b.low, b.high, b.rosters):
        raise ValueError("workshop counts disagree")
    if replay(a, selected, b.fewest) != b.low or replay(a, selected, b.most) != b.high:
        raise ValueError("invalid endpoint example")
    truth = {n >= a.threshold for n in counts}
    if claim.verdict != ("open" if len(truth) == 2 else "yes" if True in truth else "no"):
        raise ValueError("wrong decision")
    return b.rosters


def _edit(a: Archive, b: Archive) -> str:
    first, second = a.facts(), b.facts()
    x, y = first.pop("notices"), second.pop("notices")
    changed = [
        key
        for left, right in zip(x, y, strict=True)
        for key, old, new in zip(Notice._fields, left, right, strict=True)
        if old != new
    ]
    if first != second or len(changed) != 1 or changed[0] not in EDITS:
        raise ValueError("expected one notice change")
    return changed[0]


def audit(*, search: bool = False) -> dict:
    sizes = {}
    edits: Counter[str] = Counter()
    seen: set[Archive] = set()
    for width in WIDTHS:
        rosters = []
        for seed, kind in product(SEEDS, range(len(CONTRASTS))):
            draw, first, second = contrast(seed, width, kind, search=search)
            if (first.verdict, second.verdict) != CONTRASTS[kind] or draw != PICKS[seed, width, kind]:
                raise ValueError("unexpected comparison")
            edits[_edit(first.archive, second.archive)] += 1
            left, right = first.evidence.counts, second.evidence.counts
            changes = [key for key, n in left.items() if right.get(key) != n]
            if left.keys() != right.keys() or len(changes) != 1 or len(changes[0]) != 2:
                raise ValueError("expected one changed overlap")
            for claim in (first, second):
                if claim.archive in seen:
                    raise ValueError("repeated archive")
                seen.add(claim.archive)
                rosters.append(_check(claim))
        population = width + 4
        sizes[str(width)] = {
            "items": len(rosters),
            "population": population,
            "rosters": comb(2**width + population - 1, population),
            "fitting": [min(rosters), max(rosters)],
        }
    return {"search": search, "widths": sizes, "edits": dict(edits)}
