import unittest
from dataclasses import astuple, replace
from itertools import combinations
from random import Random
from string import ascii_uppercase

from iraa.workshop import checks
from iraa.workshop.coverage import District, Optimum, placements, preview, solve


def example() -> District:
    return District(
        (7, 9, 12),
        (2, 3, 2, 3),
        (
            ("B", 2, "yes"),
            ("A", 3, "yes"),
            ("B", 1, "no"),
            ("A", 4, "draft"),
            ("D", 1, "yes"),
            ("C", 1, "yes"),
            ("D", 4, "no"),
        ),
        (("east", ("ab", "bc", "a", "abc")), ("west", ("a", "c", "bc", "abc"))),
        2,
        1,
        5,
    )


class WorkshopCoverageTests(unittest.TestCase):
    def test_adapt_after_reserving(self):
        district = example()
        self.assertEqual(district.allowed, "ABC")
        self.assertEqual(preview(district, "AB"), {"east": 21, "west": 12})
        self.assertEqual(preview(district, "CA"), {"east": 16, "west": 21})
        self.assertEqual(preview(district, "BC"), {"east": 21, "west": 21})
        self.assertEqual(solve(district), Optimum(21, ("BC",), 3, 16))
        self.assertEqual(solve(replace(district, budget=4)), Optimum(16, ("AC",), 1, None))

    def test_overlaps_and_ties(self):
        district = replace(example(), teams=2, buses=(("east", ("ab", "bc", "ac", "abc")),))
        self.assertEqual(placements(district, "ABC", "east"), {"AB": 28, "AC": 28, "BC": 28})
        self.assertEqual(solve(district), Optimum(28, ("AB", "AC", "BC"), 3, None))
        self.assertEqual(checks.verify(district.sheets(), 2, 2, 5), astuple(solve(district)))

    def test_bad_data_and_impossible_commitments(self):
        district = example()
        for held in ("AD", "A", "ABCD", "A A", "AX", "AA", "ac"):
            with self.assertRaises(ValueError):
                preview(district, held)
        for change in (
            {"teams": True},
            {"fees": (5,)},
            {"reserve": 0},
            {"students": (9, 8, 0)},
            {"buses": (("one", ("aa", "a", "b", "ab")),)},
            {"buses": district.buses * 2},
            {"approvals": district.approvals + (("B", 2, "no"),)},
        ):
            with self.assertRaises(ValueError):
                replace(district, **change)
        for area in (replace(district, budget=1), replace(district, approvals=(("A", 1, "draft"),))):
            with self.assertRaisesRegex(ValueError, "no affordable"):
                solve(area)
            with self.assertRaisesRegex(ValueError, "no affordable"):
                checks.verify(area.sheets(), 2, 1, area.budget)

    def test_independent_check_matches_every_possible_hold(self):
        rng = Random(123)
        for size in range(4, 10):
            names = ascii_uppercase[:size]
            for teams in (1, 2, 3):
                area = District(
                    tuple(rng.randint(1, 9) for _ in "abcd"),
                    tuple(rng.randint(1, 4) for _ in names),
                    tuple((site, 1, "yes") for site in names),
                    tuple(
                        (name, tuple("".join(rng.sample("abcd", rng.randint(0, 4))) for _ in names))
                        for name in ("normal", "high", "low")
                    ),
                    3,
                    teams,
                    11,
                )
                choices = ["".join(row) for row in combinations(names, 3)]
                expected = {hold: preview(area, hold) for hold in choices if area.legal(hold)}
                self.assertEqual(checks.values(area.sheets(), 3, teams, 11), expected)
                self.assertEqual(checks.verify(area.sheets(), 3, teams, 11), astuple(solve(area)))
