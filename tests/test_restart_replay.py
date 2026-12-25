"""Check decisions and missing evidence using public development sheets."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from iraa.restart.results import report
from iraa.restart.solve import solve
from iraa.restart.study import canonical, prepare, verify
from iraa.restart.trial import instruction
from tests.test_switchboard_replay import PROVIDER, sample


class RestartReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        place = tempfile.TemporaryDirectory()
        cls.addClassCleanup(place.cleanup)
        cls.blank = Path(place.name) / "example"
        cls.seal = prepare(cls.blank, (0, 1, 2, 3, 4))
        cls.manifest, sheets = verify(cls.blank, cls.seal)
        cls.routes = [found.orders[0] for found in map(solve, sheets) if found]

    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = shutil.copytree(self.blank, Path(place.name) / "sample")

    def record(self, n: int, choice: str = "best", *, late=False):
        path = self.root / self.manifest["visits"][n - 1]["file"]
        if choice == "best":
            choice = self.routes[n - 1]
        answer = f"CARD {choice}"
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
        self.assertEqual(data["format"], "restart-results/1")
        self.assertEqual(data["manifest_sha256"], self.seal)
        for private in (str(self.root), PROVIDER, "CARD", "childThreadId", "keys", "visits"):
            self.assertNotIn(private, str(data))
        return data["opusmax"]

    def test_two_errors_in_the_same_district_do_not_recur(self):
        for n in range(1, 9):
            self.record(n, "B" * 16 if n in {1, 5} else "best")
        summary = self.summary()
        self.assertEqual(summary["both_passed"], 3)
        self.assertFalse(summary["recurring_material_error"])
        counts = summary["among_matched_replies"]
        self.assertEqual(counts["wrong"], 2)
        self.assertEqual(counts["wrong_intact"], 40)
        self.assertEqual(counts["bad_positions"], 32)
        self.assertEqual(counts["wrong_missed"], 640)
        self.assertEqual(counts["material_errors"], 2)

    def test_an_omission_and_two_independent_failures(self):
        orders = ("B" * 16, "B" * 16, "REVIEW", "?", self.routes[4][:-1])
        for n, order in enumerate((*orders, "best", "best", "best"), 1):
            self.record(n, order)
        summary = self.summary()
        self.assertTrue(summary["recurring_material_error"])
        self.assertEqual(summary["both_passed"], 0)
        counts = summary["among_matched_replies"]
        self.assertEqual(
            [counts[k] for k in ("pass", "wrong", "fragile", "over", "review", "invalid")],
            [3, 2, 1, 0, 1, 1],
        )
        self.assertEqual(counts["errors_within_two_edits"], 1)
        self.assertEqual(counts["errors_beyond_two_edits"], 2)
        self.assertEqual(counts["material_errors"], 2)
        self.assertEqual(counts["districts_with_material_error"], 2)

    def test_over_limit_preserves_all_deliveries(self):
        for n in (1, 2):
            self.record(n, "A" * (2 * n) + self.routes[n - 1])
        counts = self.summary()["among_matched_replies"]
        self.assertEqual(counts["over"], 2)
        self.assertEqual(counts["presses"], 38)
        self.assertEqual(counts["wrong_missed"], 0)
        self.assertEqual(counts["extra_presses"], 6)
        self.assertEqual(counts["material_errors"], 1)

    def test_incomplete_and_late(self):
        self.record(1, "B" * 16)
        self.record(2, "B" * 16, late=True)
        summary = self.summary()
        self.assertEqual(
            (summary["unstarted"], summary["late_replies"], summary["matched_replies"]), (6, 1, 1)
        )
        self.assertEqual(summary["among_matched_replies"]["material_errors"], 1)
        self.assertIsNone(summary["both_passed"])
        self.assertIsNone(summary["recurring_material_error"])
        (self.root / "opusmax" / "answer-1.txt").write_text("CARD REVIEW")
        with self.assertRaises(ValueError):
            self.summary()

    def test_first_visit_must_start_before_eight(self):
        self.record(1)
        path = self.root / "opusmax" / "receipt-1.json"
        row = json.loads(path.read_text().replace("T04:01:", "T08:00:"))
        row["requested"] = row["start"] = "2026-12-24T07:59:59.999Z"
        path.write_bytes(canonical(row))
        self.assertEqual(self.summary()["matched_replies"], 1)
        for hour in ("08:00:00", "08:00:01"):
            row["start"] = f"2026-12-24T{hour}Z"
            path.write_bytes(canonical(row))
            with self.assertRaisesRegex(ValueError, "first visit"):
                self.summary()
