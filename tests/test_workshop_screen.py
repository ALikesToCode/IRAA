import unittest
from dataclasses import replace
from unittest.mock import patch

from iraa.workshop.cases import pair
from iraa.workshop.coverage import preview
from iraa.workshop.screen import _options, improve, qualifies, screen
from tests.test_workshop_coverage import example


class WorkshopScreenTests(unittest.TestCase):
    def test_budget_allows_finishing_and_ties_are_deterministic(self):
        area = replace(example(), budget=4)
        self.assertEqual(_options(area, ""), ["A", "C"])
        self.assertEqual(improve(area).final, "AC")
        tied = replace(example(), fees=(2, 2, 2, 2), buses=(("one", ("a", "a", "a", "a")),))
        self.assertEqual(improve(tied), ("AB", "AB", 0, 0, 0))

    def test_rehearsal_has_an_improving_swap(self):
        area = pair(10301, "fee").jobs[0].area
        baseline = improve(area)
        self.assertTrue(area.legal(baseline.first))
        self.assertTrue(area.legal(baseline.final))
        self.assertEqual((baseline.initial_loss, baseline.final_loss, baseline.swaps), (5, 0, 1))

    def test_single_swaps_cannot_escape_the_receipt_example(self):
        area = pair(10301, "receipt").jobs[0].area
        found = improve(area)
        self.assertEqual(found.final_loss, 7)
        value = min(preview(area, found.final).values())
        for site in found.final:
            for alternative in _options(area, found.final.replace(site, "")):
                self.assertLessEqual(min(preview(area, alternative).values()), value)

    def test_both_criteria_and_first_qualifying_draw(self):
        def fake(seed, change):
            return {
                1: {"receipt": [6, 6], "stop": [0, 0], "fee": [0, 0]},
                2: {"receipt": [3, 3], "stop": [1, 4], "fee": [1, 1]},
                3: {"receipt": [0, 0], "stop": [1, 3], "fee": [0, 5], "approval": [0, 0]},
            }[seed][change]

        with patch("iraa.workshop.screen.losses", side_effect=fake):
            self.assertFalse(qualifies(1))
            self.assertFalse(qualifies(2))
            self.assertTrue(qualifies(3))
            self.assertEqual(screen(1)["seed"], 3)
            with self.assertRaisesRegex(ValueError, "no qualifying"):
                screen(1, limit=2)
