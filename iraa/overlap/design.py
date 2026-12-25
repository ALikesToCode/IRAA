"""Draw pairs that force a different print order without changing either total histogram."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from random import Random

from .proof import check, tight_forms, upper
from .sheet import PAIRS, Sheet, report
from .solve import solve


@dataclass(frozen=True)
class Pair:
    smaller: Sheet
    larger: Sheet
    attempt: int


@lru_cache(maxsize=512)
def pooled(n: int, absences: int, pairs: int) -> int:
    """Sharp upper bound with only the combined single and double absence totals."""
    best = -1
    for five in range(n + 1):
        for four in range(n - five + 1):
            for three in range(n - five - four + 1):
                two = pairs - 10 * five - 6 * four - 3 * three
                one = absences - 5 * five - 4 * four - 3 * three - 2 * two
                if min(one, two) >= 0 and one + two + three + four + five <= n:
                    best = max(best, three + four + five)
    return best


def blocks(sheet: Sheet) -> int:
    """Three absences must include a pair in the same block of a 2+3 split."""
    return min(
        sum(v for (i, j), v in zip(PAIRS, sheet.both, strict=True) if (i in group) == (j in group))
        for group in PAIRS
    )


def _open(sheet: Sheet) -> bool:
    for (i, j), b in zip(PAIRS, sheet.both, strict=True):
        a, c = sheet.daily[i], sheet.daily[j]
        if not max(0, a + c - sheet.size) < b < min(a, c):
            return False
    return True


def _qualify(sheet: Sheet, loose: int) -> int | None:
    if not _open(sheet):
        return None
    top, weights = upper(sheet)
    if top > loose - 1 or top >= blocks(sheet):
        return None
    try:
        ans = solve(sheet)
    except ValueError:
        return None
    if ans.maximum != top or top - ans.minimum < 2 or ans.groups < 12:
        return None
    check(sheet, top, ans.example, weights)
    return top


def draw(start: int, size: int, limit: int = 6000) -> Pair:
    rng = Random(start)
    for attempt in range(1, limit + 1):
        base = report(tuple(rng.randrange(32) for _ in range(size)))
        if not _open(base) or len(set(base.daily)) < 3:
            continue
        loose = pooled(size, sum(base.daily), sum(base.both))
        a = _qualify(base, loose)
        if a is None:
            continue
        edits = list(combinations(range(10), 2))
        rng.shuffle(edits)
        for i, j in edits:
            if base.both[i] == base.both[j]:
                continue
            try:
                other = base.swap(i, j)
            except ValueError:
                continue
            b = _qualify(other, loose)
            if b is None or abs(a - b) < 2:
                continue
            if tight_forms(base, a).isdisjoint(tight_forms(other, b)):
                return Pair(base, other, attempt) if a < b else Pair(other, base, attempt)
    raise ValueError("no qualifying pair")
