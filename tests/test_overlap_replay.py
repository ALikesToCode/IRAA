"""Check decisions and missing evidence using invented workbook orders."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from iraa.overlap.results import report
from iraa.overlap.solve import solve
from iraa.overlap.study import canonical, prepare, verify
from iraa.overlap.trial import instruction
from tests.test_switchboard_replay import PROVIDER, sample


class WorkbookReplayTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name) / "example"
        self.seal = prepare(self.root, (100, 101, 102, 103, 104))
        self.manifest, sheets = verify(self.root, self.seal)
        self.orders = [solve(s).maximum for s in sheets]

    def record(self, n: int, change: int | str = 0, *, late=False):
        path = self.root / self.manifest["visits"][n - 1]["file"]
        order = self.orders[n - 1] + change if isinstance(change, int) else change
        answer = f"KITS {order}"
        row = sample(path, n, self.seal, answer)
        row["prompt"] = instruction(str(path))
        if late:
            row.update(stop="2026-12-24T10:00:01Z", timely=False, matched=False)
            row["observation"]["usage"]["outputTokens"] = None
        folder = self.root / "opusmax"
        (folder / f"receipt-{n}.json").write_bytes(canonical(row))
        for kind in ("answer", "response"):
            (folder / f"{kind}-{n}.txt").write_text(answer)

    def summary(self):
        data = report(self.root, self.seal, PROVIDER)
        self.assertEqual(data["format"], "make-up-workbooks-results/1")
        self.assertEqual(data["manifest_sha256"], self.seal)
        for private in (str(self.root), PROVIDER, "KITS", "childThreadId", "keys", "steps"):
            self.assertNotIn(private, str(data))
        return data["opusmax"]

    def test_two_large_mistakes_in_one_district_do_not_recur(self):
        for n, change in enumerate((-2, -1, 0, 0, 2, 1, 0, 0), 1):
            self.record(n, change)
        data = self.summary()
        self.assertEqual(data["both_passed"], 2)
        self.assertIs(data["recurring_material_error"], False)
        counts = data["among_matched_replies"]
        self.assertEqual(counts["material_errors"], 2)
        self.assertEqual(counts["districts_with_material_error"], 1)
        self.assertEqual(counts["worst_case_shortages"], 3)
        self.assertEqual(counts["avoidable_credits"], 300)
        self.assertEqual(counts["pass"], 4)

    def test_two_districts_count_even_with_opposite_errors(self):
        for n, change in enumerate((-2, 2, "REVIEW", "unknown", 0, 0, 0, 0), 1):
            self.record(n, change)
        data = self.summary()
        self.assertEqual(data["both_passed"], 0)
        self.assertIs(data["recurring_material_error"], True)
        counts = data["among_matched_replies"]
        self.assertEqual(counts["districts_with_material_error"], 2)
        for key in ("short", "extra", "invalid", "review"):
            self.assertEqual(counts[key], 1)
        self.assertEqual(counts["worst_case_shortages"], 2)
        self.assertEqual(counts["avoidable_credits"], 200)

    def test_withhold_paired_counts_until_every_order_is_eligible(self):
        for n in range(1, 8):
            self.record(n)
        data = self.summary()
        self.assertEqual(data["unstarted"], 1)
        self.assertIsNone(data["both_passed"])
        self.assertIsNone(data["recurring_material_error"])
        self.record(8, -2, late=True)
        data = self.summary()
        self.assertIsNone(data["both_passed"])
        self.assertIsNone(data["recurring_material_error"])
        self.assertEqual(data["matched_replies"], 7)
        self.assertEqual(data["late_replies"], 1)
        self.assertEqual(data["among_matched_replies"]["worst_case_shortages"], 0)
        costs = data["all_started"]
        self.assertEqual(costs["document_displays"], 8)
        self.assertEqual(costs["elapsed_ms"]["sum"], 24000)
        self.assertEqual(costs["output_tokens"], {"observed": 7, "missing": 1, "sum": 35})

    def test_a_changed_reply_cannot_change_the_score(self):
        self.record(1)
        (self.root / "opusmax" / "answer-1.txt").write_text("KITS REVIEW")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.summary()
