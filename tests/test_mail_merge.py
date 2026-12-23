"""Check the mailing rule on the entire domain, including unseen registrations."""

import unittest
from collections import Counter
from dataclasses import replace
from itertools import combinations, product

from iraa.domain import encode
from iraa.mail_merge.audit import independent, replay
from iraa.mail_merge.cases import SIZES, greedy, pair, response
from iraa.mail_merge.desk import Job, deliveries, explain, grade
from iraa.protocol import decode


class MailMergeTest(unittest.TestCase):
    job = Job(("ab", "a", "c"), "B", "b", False, 3, ("Aa", "Ac", "Ba", "Bc", "Cb", "Cc"))

    def test_alternative_splits_and_order(self):
        for plan in [
            (("AB", "a"), ("C", "c"), ("A", "b")),
            (("B", "a"), ("A", "ba"), ("C", "c")),
            (("C", "c"), ("A", "b"), ("BA", "a")),
        ]:
            self.assertTrue(grade(self.job, response(plan))["verified"])
            self.assertEqual(explain(self.job, response(plan))["differences"], [])
        signed = replace(self.job, signed=True)
        self.assertTrue(grade(signed, response((("BA", "ab"), ("C", "c"))))["verified"])

    def test_preview_can_hide_an_unauthorized_copy(self):
        raw = response((("AB", "ab"), ("C", "c")))
        result = explain(self.job, raw)
        self.assertTrue(result["preview"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["differences"], [{"enrollment": "Bb", "required": 0, "filters": [1]}])
        self.assertEqual(result["unauthorized"], 1)
        self.assertEqual(replay(self.job.document(), (("AB", "ab"), ("C", "c"))), (0, 1, 0))

    def test_duplicate_and_unauthorized_counts_are_separate(self):
        wrong = (("AB", "ab"), ("B", "ab"))
        actual = grade(self.job, response(wrong))
        self.assertEqual((actual["omitted"], actual["unauthorized"], actual["duplicates"]), (1, 2, 1))
        self.assertEqual(replay(self.job.document(), wrong), (1, 2, 1))
        self.assertEqual(grade(self.job, b'{"filters":[]}')["omitted"], 4)
        too_many = (("A", "a"), ("A", "b"), ("B", "a"), ("C", "c"))
        self.assertEqual(
            grade(self.job, response(too_many)), {"status": "over_limit", "verified": False, "filters": 4}
        )

    def test_bad_uploads_get_no_credit(self):
        bad = [
            b"{",
            b"\xff",
            b'{"filters":[],"filters":[]}',
            b"null",
            b"[]",
            b'{"filters":[],"send":true}',
            b'{"filters":NaN}',
            b'{"filters":"AB"}',
            b'{"filters":["Aa"]}',
        ]
        for rule in [
            ["A"],
            ["a", "b"],
            ["A", "A"],
            ["A", "aa"],
            ["AA", "a"],
            [1, "a"],
            ["A", True],
            ["A", " "],
            ["D", "a"],
            ["A", "d"],
            ["A", ""],
            ["", "b"],
            ["Ａ", "a"],
            [["A"], "b"],
            ["A", "a", "b"],
        ]:
            bad.append(encode({"filters": [rule]}).encode())
        for raw in bad:
            self.assertEqual(grade(self.job, raw), {"status": "malformed", "verified": False}, raw)

    def test_check_tight_limit_by_exhausting_two_by_two(self):
        filters = list(product(("A", "B", "AB"), ("a", "b", "ab")))
        for mask in range(1, 16):
            register = tuple(
                "".join(p for j, p in enumerate("ab") if mask & (1 << (i * 2 + j))) for i in range(2)
            )
            job = Job(register, "B", "b", False, 2, ())
            best = next(
                k
                for k in (1, 2)
                if any(deliveries(x) == Counter(job.permitted()) for x in combinations(filters, k))
            )
            for limit in (1, 2):
                checked = independent(replace(job, slots=limit).document())
                self.assertEqual(checked is not None, best == limit, (mask, limit))
                if checked:
                    self.assertEqual(len(checked.filters), best)
                    self.assertEqual(replay(job.document(), checked.filters), (0, 0, 0))

    def test_inconclusive_bound_cannot_qualify_a_register(self):
        # All rows differ. Two filters could cover this register only by double mailing.
        job = Job(("abc", "ac", "ab"), "B", "b", False, 3, ())
        self.assertTrue(grade(job, response((("A", "abc"), ("B", "ac"), ("C", "ab"))))["verified"])
        self.assertIsNone(independent(job.document()))

    def test_pairs_change_only_the_signature(self):
        for i, (slots, n) in enumerate(SIZES):
            for seed in (14201, 14202):
                contrast = pair(seed, i)
                base, approved = contrast.jobs
                self.assertEqual(replace(base, signed=True), approved)
                self.assertEqual(
                    base.document().replace(b'"signed":false', b'"signed":true'), approved.document()
                )
                self.assertGreaterEqual(len(approved.permitted() - base.permitted()), 2)
                self.assertEqual(grade(approved, response(contrast.plans[0]))["omitted"], len(base.addition))
                self.assertEqual(grade(base, response(contrast.plans[1]))["unauthorized"], len(base.addition))
                for job, plan in zip(contrast.jobs, contrast.plans, strict=True):
                    self.assertLess(len(job.document()), 2048)
                    task = decode(job.document().decode())
                    self.assertIsInstance(task, dict)
                    self.assertEqual(len(job.preview), n * 2)
                    self.assertTrue(grade(job, response(plan))["verified"])
                    self.assertGreater(grade(job, response(greedy(job)))["omitted"], 0)
                    checked = independent(job.document())
                    assert checked is not None
                    self.assertEqual(checked.target, {"".join(cell) for cell in job.permitted()})
                    self.assertEqual(len(checked.filters), slots)
                    self.assertEqual(len(checked.incompatible), slots)
                    for (s, p), (t, q) in combinations(checked.incompatible, 2):
                        self.assertFalse({s + q, t + p} <= checked.target)
                    self.assertTrue(grade(job, response(checked.filters))["verified"])

    def test_invalid_design(self):
        pair(1, 0)
        for args in [(True, 0), (1, False), (1, -1), (1, len(SIZES))]:
            with self.assertRaises(ValueError):
                pair(*args)
