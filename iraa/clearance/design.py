"""One changed policy entry, the same evidence and funding on both days."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random

from .sheet import RECORDS, Checks, N, Sheet, distance
from .solve import COLUMNS, affordable, covers, orders, safe_mask


@dataclass(frozen=True)
class Pair:
    before: Sheet
    after: Sheet
    attempt: int


def propose(rng: Random) -> Checks:
    # Require all three checks to separate different sets of records, even
    # after reversing a yes/no convention. Balance the answers to each.
    pool = [i for i in range(1 << (RECORDS - 1)) if 3 <= i.bit_count() <= 5]
    rows = []
    for _ in range(N):
        a, b, c = (x ^ rng.choice((0, 255)) for x in rng.sample(pool, 3))
        rows.append((a, b, c))
    return tuple(rows)


def qualifies(mask: int) -> bool:
    return (
        18 <= mask.bit_count() <= 500
        and 2 <= (mask & affordable()).bit_count() <= 14
        and all(sum(bool(mask & option) for option in column) >= 2 for column in COLUMNS)
    )


def change(letters: str, i: int, target: str) -> str:
    return letters[:i] + target + letters[i + 1 :]


def find_pair(checks: Checks, rng: Random, attempt: int) -> Pair | None:
    masks = covers(checks)
    for _ in range(6):
        actions = "".join(rng.sample("IIIHHHWW", RECORDS))
        draft = Sheet(actions, checks)
        first = safe_mask(draft, masks)
        if not qualifies(first):
            continue
        candidates = rng.sample([i for i, a in enumerate(actions) if a != "W"], 6)
        left = orders(first & affordable())
        for i in candidates:
            revised = Sheet(change(actions, i, "W"), checks)
            second = safe_mask(revised, masks)
            if first & second & affordable() or not qualifies(second):
                continue
            right = orders(second & affordable())
            if min(distance(a, b) for a in left for b in right) >= 4:
                return Pair(draft, revised, attempt)
    return None


def draw(key: int) -> Pair:
    rng = Random(key)
    for attempt in range(1, 10001):
        result = find_pair(propose(rng), rng, attempt)
        if result is not None:
            return result
    raise ValueError("no eligible pair in the announced search")
