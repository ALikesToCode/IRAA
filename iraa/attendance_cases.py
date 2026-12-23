"""Paired workshop archives with the same totals and a changed overlap."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import combinations
from random import Random

from .attendance import Archive, Bounds, Evidence, Notice, bounds, resolve

SEEDS = (10007, 10039)
WIDTHS = (4, 5)
VERDICTS = ("yes", "no", "open")
CONTRASTS = (("yes", "no"), ("no", "open"), ("open", "yes"))
EDITS = ("count", "issued", "source", "edition")
# The audit can recover the first qualifying draw independently of this shortcut.
PICKS = {
    (10007, 4, 0): 9,
    (10007, 4, 1): 1,
    (10007, 4, 2): 2,
    (10007, 5, 0): 127,
    (10007, 5, 1): 1,
    (10007, 5, 2): 2,
    (10039, 4, 0): 14,
    (10039, 4, 1): 1,
    (10039, 4, 2): 1,
    (10039, 5, 0): 14,
    (10039, 5, 1): 6,
    (10039, 5, 2): 1,
}


@dataclass(frozen=True)
class Claim:
    archive: Archive
    evidence: Evidence
    limits: Bounds

    @property
    def verdict(self) -> str:
        return self.limits.verdict(self.archive.threshold)

    def goal(self) -> dict[str, str]:
        return {
            "verdict": self.verdict,
            "sources": self.evidence.sources,
            "range": self.limits.interval(),
            "low": self.limits.fewest,
            "high": self.limits.most,
        }


def _draw(rng: Random, workshops: str, size: int) -> tuple[dict[str, int], str, str] | None:
    people = range(size)
    names = {s: set(rng.sample(people, rng.randint(2, size - 2))) for s in workshops}
    if len({frozenset(members) for members in names.values()}) != len(workshops):
        return None
    counts = {s: len(members) for s, members in names.items()}
    pairs = ["".join(k) for k in combinations(workshops, 2)]
    rng.shuffle(pairs)
    for a, b in pairs[: 3 * len(workshops) - 8]:
        counts[a + b] = len(names[a] & names[b])
    return counts, pairs[0], pairs[-1]


def _choices(rng: Random, counts: dict[str, int], key: str, size: int) -> list[int]:
    a, b = key
    values = list(range(max(0, counts[a] + counts[b] - size), min(counts[a], counts[b]) + 1))
    values.remove(counts[key])
    rng.shuffle(values)
    return values


def _thresholds(workshops: str, counts: dict[str, int], size: int) -> range:
    # Even the strongest bound from total visits alone must leave the decision open.
    total = sum(counts[s] for s in workshops)
    width = len(workshops)
    lower = max(0, (total - size + width - 2) // (width - 1))
    upper = min(size, total // 2, total - max(counts[s] for s in workshops))
    return range(max(3, lower + 1), min(upper, size - 1) + 1)


def _archives(
    rng: Random,
    sessions: str,
    size: int,
    threshold: int,
    counts: dict[str, int],
    key: str,
    withdrawn: str,
    alternate: int,
    edit: str,
) -> tuple[Archive, Archive]:
    metrics = (*sessions, *sorted([k for k in counts if len(k) == 2] + [withdrawn]))
    edition, cutoff = rng.randrange(20, 90), rng.randrange(50, 95)
    ids = iter(rng.sample(range(10, 100), 90))
    notices = []
    for metric in metrics:
        for age in (rng.randint(12, 20), rng.randint(2, 10)):
            count = rng.randrange(1 + min(counts[s] for s in metric))
            if age < 12:
                count = counts.get(metric, "-")
            notices.append(Notice(next(ids), edition, cutoff - age, "office", metric, count))
    for extra in ("source", "edition", "issued", "source", "edition", "issued"):
        metric = rng.choice(metrics)
        row = Notice(next(ids), edition, cutoff - 1, "office", metric, rng.randrange(size + 1))
        notices.append(
            {
                "edition": row._replace(edition=edition + 1),
                "issued": row._replace(issued=cutoff + 2),
                "source": row._replace(source="blog"),
            }[extra]
        )
    correction = Notice(next(ids), edition, cutoff, "office", key, alternate)
    old = {
        "edition": correction._replace(edition=edition - 1),
        "issued": correction._replace(issued=cutoff + 1),
        "source": correction._replace(source="blog"),
        "count": correction._replace(count=counts[key]),
    }[edit]
    notices.append(old)
    rng.shuffle(notices)
    before = Archive(sessions, size, threshold, edition, cutoff, metrics, tuple(notices))
    notices[notices.index(old)] = correction
    return before, replace(before, notices=tuple(notices))


def _candidate(rng: Random, width: int, kind: int, edit: str) -> tuple[Claim, Claim] | None:
    sessions, size = "ABCDE"[:width], width + 4
    draw = _draw(rng, sessions, size)
    if not draw:
        return None
    counts, key, withdrawn = draw
    first = bounds(size, sessions, counts)
    if first is None:
        raise ValueError("lost a known workshop roster")
    wanted = CONTRASTS[kind]
    choices = list(_thresholds(sessions, counts, size))
    rng.shuffle(choices)
    for alternate in _choices(rng, counts, key, size):
        second = bounds(size, sessions, {**counts, key: alternate})
        if second is None:
            continue
        for threshold in choices:
            if {first.verdict(threshold), second.verdict(threshold)} != set(wanted):
                continue
            a, b = _archives(rng, sessions, size, threshold, counts, key, withdrawn, alternate, edit)
            left, right = Claim(a, resolve(a), first), Claim(b, resolve(b), second)
            if left.evidence.counts != counts or right.evidence.counts != {**counts, key: alternate}:
                raise ValueError("published notices do not match the counts")
            return (left, right) if left.verdict == wanted[0] else (right, left)
    return None


@lru_cache(maxsize=64)
def contrast(seed: int, width: int, kind: int, *, search: bool = False) -> tuple[int, Claim, Claim]:
    if width not in WIDTHS or not 0 <= kind < len(CONTRASTS):
        raise ValueError("unknown attendance comparison")
    edit = EDITS[(seed // 16 + len(CONTRASTS) * WIDTHS.index(width) + kind) % len(EDITS)]
    pick = None if search else PICKS.get((seed, width, kind))
    for draw in (pick,) if pick else range(1, 10001):
        rng = Random(f"iraa/attendance/1/{seed}/{width}/{kind}/{draw}")
        pair = _candidate(rng, width, kind, edit)
        if pair:
            return draw, *pair
    raise ValueError("no qualifying attendance pair")
