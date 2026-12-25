"""Compare a narrower search and a perfect-keypad control on public examples."""

from __future__ import annotations

from collections import Counter

from .crosscheck import rebuild, verify_order
from .design import draw
from .sheet import ALL, HOME, KEYS, LIMIT, SIZE, Sheet
from .solve import Cover, extend, inverse
from .trial import evaluate


def strength(cover: Cover) -> tuple[int, int, int]:
    intact, both = cover
    low = both & ((1 << SIZE) - 1)
    return -min(low.bit_count(), (both >> SIZE).bit_count()), -both.bit_count(), -intact.bit_count()


def search(sheet: Sheet, width: int | None, reliable: bool = False) -> str:
    rules = tuple(inverse(column) for column in sheet.columns)
    current = {(HOME, HOME): ""}
    seen = set(current)
    for _ in range(LIMIT):
        upcoming = {}
        for state, suffix in current.items():
            for key, rule in zip(KEYS, rules, strict=True):
                if reliable:
                    mask = rule(state[0])
                    new = mask, mask
                else:
                    new = extend(state, rule)
                if not new or new in seen:
                    continue
                word = key + suffix
                if new == (ALL, ALL):
                    return word
                if new not in upcoming or word < upcoming[new]:
                    upcoming[new] = word
        best = sorted(upcoming, key=lambda k: (strength(k), upcoming[k]))[:width]
        current = {k: upcoming[k] for k in best}
        seen.update(current)
    return "REVIEW"


def controls(seed: int) -> dict[str, Counter[str]]:
    pair = draw(seed)
    left, right = rebuild(pair.before), rebuild(pair.after)
    results = {}
    for sheet, safe, opposite in [(pair.before, left, right), (pair.after, right, left)]:
        runs = {
            "exact": safe[0],
            "other": opposite[0],
            "reliable": search(sheet, None, True),
            **{str(w): search(sheet, w) for w in (1, 4, 16, 64, 256, 1024)},
        }
        for rule, order in runs.items():
            outcome = evaluate(sheet, "CARD " + order)
            if order != "REVIEW":
                verify_order(sheet, order, outcome)
            counts = results.setdefault(rule, Counter())
            counts[outcome.decision] += 1
            counts["substantial"] += int(bool(outcome.material))
    return results


def main() -> None:
    totals: dict[str, Counter[str]] = {}
    for seed in range(24):
        for rule, counts in controls(seed).items():
            totals.setdefault(rule, Counter()).update(counts)
    for rule, counts in totals.items():
        print(rule, dict(counts))


if __name__ == "__main__":
    main()
