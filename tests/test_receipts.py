import unittest
from dataclasses import replace
from itertools import combinations, product

from iraa.receipts.desk import Desk, conflicts, readings
from iraa.receipts.pilot import pilot, sample
from iraa.receipts.planning import Plan, cheapest

BATCH = Desk("AB", (("AB", 1),), (("A", 1), ("B", 1), ("A", 2)))


def minimum_by_display(desk):
    prices = []
    for length in range(len(desk.pages) + 1):
        for pages in combinations(desk.codes, length):
            request = "".join(pages)
            if not conflicts(desk, request):
                prices.append(desk.cost(request))
    return min(prices, default=None)


class ReceiptRecovery(unittest.TestCase):
    def test_visible_erasure_and_unmarked_delay_give_different_answers(self):
        self.assertEqual(cheapest(BATCH, "current"), Plan(1, "a"))
        self.assertEqual(cheapest(BATCH, "erasure"), Plan(2, "ab"))
        self.assertEqual(conflicts(BATCH, "ab"), {("A", "B")})
        self.assertEqual(readings(BATCH, "ab", "A") & readings(BATCH, "ab", "B"), {("", "")})
        self.assertEqual(cheapest(BATCH), Plan(3, "ac"))
        self.assertFalse(conflicts(BATCH, "ac"))
        self.assertEqual(cheapest(replace(BATCH, current="b")), Plan(1, "b"))
        self.assertIsNone(cheapest(replace(BATCH, pages=BATCH.pages[:2])))

    def test_one_page_may_lack_several_deliveries_but_cannot_invent_them(self):
        desk = Desk("ABC", (("ABC", 2),), (("ABC", 2), ("BAC", 2)))
        views = readings(desk, "ab", "AB")
        self.assertEqual(len(views), 7)
        self.assertIn(("", "BA"), views)
        self.assertIn(("AB", "A"), views)
        self.assertNotIn(("A", "B"), views)
        self.assertNotIn(("ABC", "BA"), views)
        self.assertEqual(cheapest(desk), Plan(4, "ab"))

    def test_every_three_page_catalogue_for_three_schools(self):
        groups = ("A", "B", "C", "AB", "BC", "AC", "ABC")
        for a, b, c in product(groups, repeat=3):
            for current in ("", "c"):
                desk = Desk("ABC", (("ABC", 2),), ((a, 2), (b, 3), (c, 1)), current)
                plan = cheapest(desk)
                self.assertEqual(plan.cost if plan else None, minimum_by_display(desk))
                if plan:
                    self.assertFalse(conflicts(desk, plan.request))

    def test_redundant_checks_and_inconsistent_counts(self):
        fixed = replace(BATCH, totals=(("AB", 1), ("A", 0)))
        self.assertEqual(cheapest(fixed), Plan(0, ""))
        self.assertEqual(fixed.histories(), ["B"])
        impossible = replace(BATCH, totals=(("AB", 1), ("A", 1), ("B", 1)))
        for fn in (cheapest, lambda d: conflicts(d, "ab")):
            with self.assertRaisesRegex(ValueError, "no possible history"):
                fn(impossible)
        for request in ("aa", "d"):
            with self.assertRaisesRegex(ValueError, "request"):
                conflicts(fixed, request)
        for fields in ({"current": "z"}, {"pages": (("A", True),)}, {"totals": (("AB", 3),)}):
            with self.assertRaises(ValueError):
                replace(BATCH, **fields)

    def test_development_sample_keeps_infeasible_cases(self):
        self.assertEqual(sample(1), sample(1))
        summary = pilot(64)
        self.assertEqual(summary["solvable_both"], 58)
        self.assertEqual(summary["solvable_neither"], 6)
        self.assertEqual(summary["solvable_only_with_certification"], 0)
        self.assertEqual(summary["unsafe_without_certification_among_both"], 24)
        self.assertEqual(summary["cheaper_when_certified_among_both"], 20)
        for row in summary["below_safe_price_among_both"].values():
            self.assertEqual(row, {"current": 55, "erasure": 43})
        for row in summary["unsafe_among_both"].values():
            self.assertEqual(row, {"current": 55, "erasure": 47, "delayed": 0})
