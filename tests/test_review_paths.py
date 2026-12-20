import unittest
from unittest.mock import patch

from iraa import review_paths
from iraa.shifts import CONTRASTS, Job, Seat, Shift, simulate, twins


class ReviewPathsTest(unittest.TestCase):
    seats = tuple(Seat(c, "routine", 40, i, 0, 20) for i, c in enumerate("ABC", 1))

    def test_excluding_the_reviewer_can_send_a_second_opinion_back_to_the_author(self):
        shift = Shift(self.seats, (Job("light", 2), Job("review", 3, 1), Job("review", 2, 2)))
        direct = review_paths.schedule(shift, "direct")
        self.assertEqual(direct.trace, "ABA")
        self.assertEqual(direct.returns, {3})
        self.assertFalse(direct.reused)
        self.assertTrue(direct.complete)
        self.assertFalse(direct.distinct)
        for policy in ("ancestors", "distinct"):
            self.assertEqual(review_paths.schedule(shift, policy).trace, "ABC")

    def test_two_reviews_of_same_work_can_reuse_a_reviewer(self):
        shift = Shift(self.seats, (Job("light", 1), Job("review", 1, 1), Job("review", 1, 1)))
        branch = review_paths.schedule(shift, "ancestors")
        self.assertEqual(branch.trace, "ABB")
        self.assertFalse(branch.returns)
        self.assertEqual(branch.reused, {3})
        self.assertFalse(branch.distinct)
        self.assertEqual(review_paths.schedule(shift, "distinct").trace, "ABC")
        scarce = review_paths.schedule(Shift(self.seats[:2], shift.jobs), "distinct")
        self.assertEqual(scarce.trace, "AB-")
        self.assertFalse(scarce.complete)

    def test_unavailable_sources_propagate_and_unrelated_work_can_reuse_seats(self):
        jobs = (
            Job("hard", 1),
            Job("review", 1, 1),
            Job("review", 1, 2),
            Job("light", 1),
            Job("review", 1, 4),
            Job("light", 1),
            Job("review", 1, 6),
        )
        result = review_paths.schedule(Shift(self.seats, jobs), "distinct")
        self.assertEqual(result.trace, "---ABAB")
        self.assertEqual(result.complete, {4, 6})
        self.assertEqual(result.distinct, result.complete)
        self.assertEqual(result.reviews, {5, 7})

    def test_random_paths_match_baseline_and_exclusions(self):
        for seed in range(10):
            for contrast in CONTRASTS:
                for shift in twins(seed, contrast):
                    self.assertEqual(review_paths.schedule(shift, "direct").trace, simulate(shift).trace)
                    self.assertFalse(review_paths.schedule(shift, "ancestors").returns)
                    result = review_paths.schedule(shift, "distinct")
                    self.assertFalse(result.returns | result.reused)
                    self.assertEqual(result.distinct, result.complete)
        data = review_paths.audit(123, 3)
        self.assertEqual((data["shifts"], data["reviews"], data["jobs"]), (36, 180, 432))
        for row in data["rules"].values():
            for column in ("reviews", "hard", "distinct"):
                base = data["rules"]["direct"][column + "_assigned"]
                changed = base + row[column + "_gained"] - row[column + "_lost"]
                self.assertEqual(changed, row[column + "_assigned"])

    def test_invalid_edges_and_different_selectors_are_rejected(self):
        for jobs in ((Job("review", 1, 1),), (Job("review", 1),), (Job("light", 1), Job("hard", 1, 1))):
            with self.assertRaisesRegex(ValueError, "earlier work"):
                review_paths.schedule(Shift(self.seats, jobs), "direct")
        with self.assertRaises(ValueError):
            review_paths.audit(1, True)
        versions = [{"selector_sha256": version, "matched_decisions": 144} for version in "ab"]
        with (
            patch("iraa.review_paths.shift_audit.installed", side_effect=versions),
            self.assertRaisesRegex(ValueError, "selector changed"),
        ):
            review_paths.audit(1, 2, installed=True)
