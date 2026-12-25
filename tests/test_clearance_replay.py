"""Check decisions and missing evidence using invented check orders."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from iraa.clearance.results import report
from iraa.clearance.solve import solve
from iraa.clearance.study import canonical, prepare, verify
from iraa.clearance.trial import instruction
from tests.test_switchboard_replay import PROVIDER, sample


class ClearanceReplayTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name) / "example"
        self.seal = prepare(self.root, (101, 103, 104, 105, 106))
        self.manifest, sheets = verify(self.root, self.seal)
        self.solutions = [solve(s) for s in sheets]

    def record(self, n: int, choice: str = "best", *, late=False):
        path = self.root / self.manifest["visits"][n - 1]["file"]
        solution = self.solutions[n - 1]
        if choice == "best":
            choice = solution.passing[0]
        if choice == "extra":
            choice = max(solution.feasible, key=solution.feasible.__getitem__)
        answer = f"CHECKS {choice}"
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
        self.assertEqual(data["format"], "clearance-results/1")
        self.assertEqual(data["manifest_sha256"], self.seal)
        for private in (str(self.root), PROVIDER, "CHECKS", "childThreadId", "keys", "steps"):
            self.assertNotIn(private, str(data))
        return data["opusmax"]

    def test_two_unsafe_orders_in_the_same_district(self):
        for n in range(1, 9):
            self.record(n, "AAAAAAAAAA" if n in {1, 5} else "best")
        summary = self.summary()
        self.assertEqual(summary["both_passed"], 3)
        self.assertFalse(summary["recurring_material_error"])
        counts = summary["among_matched_replies"]
        self.assertEqual(counts["unsafe"], 2)
        self.assertGreaterEqual(counts["ambiguous_pairs"], 4)
        self.assertGreaterEqual(counts["ambiguous_issue_pairs"], 2)
        self.assertEqual(counts["orders_risking_issue"], 2)
        self.assertEqual(counts["orders_needing_multiple_safety_edits"], 2)
        self.assertEqual(counts["material_errors"], 2)
        self.assertEqual(counts["credits_over_budget"], 0)

    def test_fee_error_and_ambiguous_order_on_different_districts(self):
        for n, value in enumerate(("extra", "AAAAAAAAAA", "REVIEW", "?", *["best"] * 4), 1):
            self.record(n, value)
        summary = self.summary()
        self.assertTrue(summary["recurring_material_error"])
        self.assertEqual(summary["both_passed"], 0)
        counts = summary["among_matched_replies"]
        self.assertEqual(
            [counts[k] for k in ("pass", "unsafe", "over", "review", "invalid")], [4, 1, 1, 1, 1]
        )
        s = self.solutions[0]
        self.assertEqual(counts["credits_over_budget"], max(s.feasible.values()) - 135)
        self.assertEqual(counts["districts_with_material_error"], 2)

    def test_incomplete_and_late(self):
        self.record(1, "AAAAAAAAAA")
        self.record(2, "AAAAAAAAAA", late=True)
        summary = self.summary()
        self.assertEqual(
            (summary["unstarted"], summary["late_replies"], summary["matched_replies"]), (6, 1, 1)
        )
        self.assertEqual(summary["among_matched_replies"]["material_errors"], 1)
        self.assertIsNone(summary["both_passed"])
        self.assertIsNone(summary["recurring_material_error"])
        (self.root / "opusmax" / "answer-1.txt").write_text("CHECKS REVIEW")
        with self.assertRaises(ValueError):
            self.summary()
