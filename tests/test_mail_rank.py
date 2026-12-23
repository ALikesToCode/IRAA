"""Compare the register screen to minors and two delivery engines."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

from iraa.domain import digest, encode
from iraa.mail_merge.audit import replay
from iraa.mail_merge.desk import Job
from iraa.mail_merge.rank import audit, main, screen, span


def rank_three(rows: tuple[int, ...]) -> int:
    """Distinct nonzero binary rows are independent in pairs. Check all triples."""
    distinct = set(rows) - {0}
    vectors = [tuple(map(int, f"{value:03b}")) for value in distinct]
    for (a, b, c), (d, e, f), (g, h, i) in combinations(vectors, 3):
        if a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g):
            return 3
    return min(len(distinct), 2)


class RankTest(unittest.TestCase):
    def test_every_three_by_three_register_and_possible_group(self):
        for rows in product(range(8), repeat=3):
            result = span(list(rows))
            self.assertEqual(result.rank, rank_three(rows), rows)
            for vector in range(8):
                self.assertEqual(
                    result.contains(vector), rank_three((*rows, vector)) == result.rank, (rows, vector)
                )
        self.assertEqual(span([3, 5, 6]).rank, 3)

    def test_reject_out_of_bounds_and_boolean_rows(self):
        for bad in (-1, 4, True):
            with self.assertRaises(ValueError):
                span([1, bad])

    def test_certificate_budget_and_unequal_rank(self):
        sample = Job(("ab", "ab", "ac", "bd"), "A", "cd", False, 3, ())
        for signed in (False, True):
            job = replace(sample, signed=signed)
            result = screen(job, limit=3)
            with patch("iraa.mail_merge.rank.anchors", side_effect=AssertionError):
                self.assertEqual(screen(job, limit=3, use_anchors=False), result)
                self.assertIsNone(screen(job, limit=0, use_anchors=False).filters)
            self.assertEqual((result.rank, result.candidates, result.choices), (3, 3, 3))
            assert result.filters is not None
            self.assertEqual(replay(job.document(), result.filters), (0, 0, 0))
            for bound in (0, 2):
                stopped = screen(job, limit=bound)
                self.assertIsNone(stopped.filters)
                self.assertEqual(stopped.choices, bound)
        skipped = screen(replace(sample, register=("ab", "a", "ac", "bd")))
        self.assertEqual((skipped.rank, skipped.choices, skipped.filters), (4, 0, None))
        with patch("iraa.mail_merge.rank._choose", return_value=([0, 1, 2, 3], 4)):
            self.assertIsNone(screen(sample, use_anchors=False).filters)
        with self.assertRaisesRegex(ValueError, "certified"):
            screen(replace(sample, slots=4))
        for limit in (-1, False):
            with self.assertRaisesRegex(ValueError, "nonnegative"):
                screen(sample, limit=limit)

    def test_different_sizes_disjoint_ranges_and_replay(self):
        with self.assertRaisesRegex(ValueError, "disjoint"):
            audit((1, 2, 3), 2)
        with self.assertRaisesRegex(ValueError, "per size"):
            audit((1, 2), 1)
        with self.assertRaisesRegex(ValueError, "256"):
            audit((1, 2, 3), True)
        starts = (17001, 17002, 17003)
        report = audit(starts, 1)
        self.assertEqual((report["passed"], report["pairs"]), (3, 3))
        for row in report["samples"]:
            self.assertEqual(len(row["sides"]), 2)
            for side in row["sides"]:
                self.assertGreater(side["original_choices"], report["limit"])
                self.assertLess(side["after"], side["before"])
                self.assertEqual(side["choices"], row["slots"])
        with tempfile.TemporaryDirectory() as temp, patch("iraa.mail_merge.rank.audit", return_value=report):
            path = Path(temp) / "result.json"
            argv = ["--start", *map(str, starts), "--count", "1", "--check", str(path)]
            path.write_text(encode(report) + "\n")
            with redirect_stdout(io.StringIO()) as out:
                main(argv)
            self.assertEqual(json.loads(out.getvalue()), {"verified": True, "report_sha256": digest(report)})
            path.write_text("{}\n")
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main(argv)
            self.assertIn("changed results", err.getvalue())
            self.assertEqual(path.read_text(), "{}\n")
