"""Check amendment certificates with small examples and full delivery replay."""

import json
import unittest
from dataclasses import replace
from itertools import combinations

from iraa.mail_merge.amendment_check import anchors, requires_two_changes, search
from iraa.mail_merge.amendments import FULL, SHORT, SIZES, amendment
from iraa.mail_merge.audit import replay
from iraa.mail_merge.cases import greedy, response
from iraa.mail_merge.desk import Job, grade
from iraa.mail_merge.shortcut import recover


class AmendmentProof(unittest.TestCase):
    small = Job(("ab", "ab", "ac", "bd"), "A", "cd", False, 3, ())
    fixed = (4, 10, 15)

    def test_changed_school_is_never_a_witness(self):
        for signed in (False, True):
            job = replace(self.small, signed=signed)
            self.assertTrue(requires_two_changes(job, self.fixed))
            self.assertTrue(requires_two_changes(job, anchors(job)))
            self.assertTrue(all(index // 4 != 0 for index in anchors(job)))
            # Both certificates prove three slots. They can induce different search orders.
            for fixed, steps in ((anchors(job), 3), (self.fixed, 5 if signed else 3)):
                self.assertIsNone(search(job, fixed, steps - 1).filters)
                exact = search(job, fixed, steps)
                self.assertEqual(exact.choices, steps)
                self.assertIsNotNone(exact.filters)
                self.assertEqual(replay(job.document(), exact.filters or ()), (0, 0, 0))

    def test_every_feasible_signed_cover_must_use_two_different_filters(self):
        job = replace(self.small, signed=True)

        # Enumerate rectangles directly from sets of school and program codes.
        def nonempty(values):
            return ["".join(group) for n in range(1, 5) for group in combinations(values, n)]

        wanted = job.permitted()
        rectangles = [
            {(s, p) for s in ss for p in pp}
            for ss in nonempty(job.schools)
            for pp in nonempty(job.programs)
            if all((s, p) in wanted for s in ss for p in pp)
        ]
        covers = [
            parts
            for parts in combinations(rectangles, 3)
            if sum(map(len, parts)) == len(wanted) and set.union(*parts) == wanted
        ]
        self.assertTrue(covers)
        for parts in covers:
            self.assertEqual(sum(bool(group & {("A", "c"), ("A", "d")}) for group in parts), 2)

    def test_reject_bad_or_insufficient_proofs(self):
        for fixed in [
            (4, 10),
            (4, 10, 10),
            (4, 10, 14),
            (4, -1, 15),
            (4, 10, 16),
            (4, 10, True),
            (0, 10, 15),
            (4, 5, 10),
        ]:
            with self.subTest(fixed=fixed):
                self.assertFalse(requires_two_changes(self.small, fixed))
                with self.assertRaises(ValueError):
                    search(self.small, fixed, 3)
        for changes in (
            {"addition": "c"},
            {"addition": "cc"},
            {"addition": "ca"},
            {"addition": "cf"},
            {"school": "Z"},
            {"register": ("ab", "ab", "acd", "bd")},
        ):
            self.assertFalse(requires_two_changes(replace(self.small, **changes), self.fixed))

    def test_choice_limit(self):
        self.assertEqual(search(self.small, self.fixed, 0).choices, 0)
        for limit in (-1, True):
            with self.assertRaises(ValueError):
                search(self.small, self.fixed, limit)

    def test_no_conflicting_enrollments(self):
        job = replace(self.small, register=("ab", "ab", "ab", "ab"))
        self.assertEqual(len(anchors(job)), 1)
        self.assertFalse(requires_two_changes(job, anchors(job)))

    def test_generated_pair_needs_more_than_the_short_search(self):
        contrast = amendment(16001, 0)
        docs = [json.loads(job.document()) for job in contrast.jobs]
        self.assertEqual([d["supplement"].pop("signed") for d in docs], [False, True])
        self.assertEqual(*docs)
        for job, plan in zip(contrast.jobs, contrast.plans, strict=True):
            fixed = anchors(job)
            self.assertTrue(requires_two_changes(job, fixed))
            self.assertTrue(grade(job, response(plan))["verified"])
            self.assertIsNone(search(job, fixed, SHORT).filters)
            result = search(job, fixed, FULL)
            self.assertIsNotNone(result.filters)
            self.assertEqual(search(job, fixed, result.choices).filters, result.filters)
            self.assertIsNone(search(job, fixed, result.choices - 1).filters)
            self.assertEqual(replay(job.document(), result.filters or ()), (0, 0, 0))
            for wrong in (recover(job).filters, recover(job, complements=False).filters, greedy(job)):
                self.assertFalse(grade(job, response(wrong))["verified"])

    def test_input_validation(self):
        for seed, size in ((True, 0), (1, False), (1, -1), (1, len(SIZES))):
            with self.assertRaises(ValueError):
                amendment(seed, size)
