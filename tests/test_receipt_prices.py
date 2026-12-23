from dataclasses import replace
from itertools import combinations
from unittest import TestCase

from iraa.receipts.pilot import sample
from iraa.receipts.planning import cheapest


def displays(desk):
    # Each page occupies four bits, one for each school it can show.
    assert all(len(group) <= 4 for group, _ in desk.pages)
    for status in range(1 << len(desk.schools)):
        got = {s for i, s in enumerate(desk.schools) if status >> i & 1}
        if not all(len(got.intersection(group)) == value for group, value in desk.totals):
            continue
        full = 0
        omissions = {0}
        for i, (group, _) in enumerate(desk.pages):
            bits = sum(1 << (4 * i + j) for j, s in enumerate(group) if s in got)
            full |= bits
            if desk.codes[i] not in desk.current:
                subset = bits
                while subset:
                    omissions.add(subset)
                    subset = (subset - 1) & bits
        yield [full ^ hide for hide in omissions]


def distinguishes(views, mask):
    seen = set()
    for versions in views:
        visible = {v & mask for v in versions}
        if not visible.isdisjoint(seen):
            return False
        seen.update(visible)
    return True


def minimum(desk, views):
    best = None
    for length in range(len(desk.pages) + 1):
        for pages in combinations(range(len(desk.pages)), length):
            cost = sum(desk.pages[i][1] for i in pages)
            if best is not None and cost >= best:
                continue
            if distinguishes(views, sum(15 << (4 * i) for i in pages)):
                best = cost
    return best


class ReceiptPrices(TestCase):
    def test_all_development_prices_by_projecting_complete_displays(self):
        histories = variants = 0
        for seed in range(1, 65):
            for current in ("", "a"):
                desk = replace(sample(seed), current=current)
                views = list(displays(desk))
                histories += len(views)
                variants += sum(map(len, views))
                plan = cheapest(desk)
                self.assertEqual(minimum(desk, views), plan.cost if plan else None)
        self.assertEqual((histories, variants), (3440, 96425))
