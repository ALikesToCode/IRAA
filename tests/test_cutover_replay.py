"""Check decisions and missing evidence using development cutovers."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from iraa.cutover.results import report
from iraa.cutover.solve import solve
from iraa.cutover.study import canonical, prepare, verify
from iraa.cutover.trial import instruction
from tests.test_switchboard_replay import PROVIDER, sample


class CutoverReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        place = tempfile.TemporaryDirectory()
        cls.addClassCleanup(place.cleanup)
        cls.blank = Path(place.name) / "example"
        cls.seal = prepare(cls.blank, (0, 1, 2, 3, 4))
        cls.manifest, sheets = verify(cls.blank, cls.seal)
        cls.routes = [solve(s).shortest() for s in sheets]

    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = shutil.copytree(self.blank, Path(place.name) / "sample")

    def record(self, n: int, choice: str = "best", *, late=False):
        path = self.root / self.manifest["visits"][n - 1]["file"]
        if choice == "best":
            choice = self.routes[n - 1]
        answer = f"MOVE {choice}"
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
        self.assertEqual(data["format"], "cutover-results/1")
        self.assertEqual(data["manifest_sha256"], self.seal)
        for private in (str(self.root), PROVIDER, "MOVE", "childThreadId", "keys", "visits"):
            self.assertNotIn(private, str(data))
        return data["opusmax"]

    def test_two_errors_in_the_same_district_do_not_recur(self):
        for n in range(1, 9):
            self.record(n, "ABCDEFGHIJK" if n in {1, 5} else "best")
        summary = self.summary()
        self.assertEqual(summary["both_passed"], 3)
        self.assertFalse(summary["recurring_material_error"])
        counts = summary["among_matched_replies"]
        self.assertEqual(counts["gap"], 2)
        self.assertEqual(counts["orders_closing_several_services"], 2)
        self.assertGreaterEqual(counts["closed_services_across_orders"], 4)
        self.assertEqual(counts["material_errors"], 2)
        self.assertEqual(counts["wrong_final_desks"], 0)

    def test_near_miss_and_handoff_failures(self):
        orders = ("ABCDEFGHIJK", "ABCDEFGHIJK", "REVIEW", "?", self.routes[4][:-1], self.routes[1])
        for n, order in enumerate((*orders, "best", "best"), 1):
            self.record(n, order)
        summary = self.summary()
        self.assertTrue(summary["recurring_material_error"])
        self.assertEqual(summary["both_passed"], 0)
        counts = summary["among_matched_replies"]
        self.assertEqual(
            [counts[k] for k in ("pass", "gap", "unfinished", "over", "review", "invalid")],
            [2, 3, 1, 0, 1, 1],
        )
        self.assertEqual(counts["wrong_final_desks"], 1)
        self.assertEqual(counts["orders_closing_one_service"], 1)
        self.assertEqual(counts["errors_within_two_edits"], 1)
        self.assertEqual(counts["errors_beyond_two_edits"], 3)
        self.assertEqual(counts["material_errors"], 2)
        self.assertEqual(counts["districts_with_material_error"], 2)

    def test_over_limit_preserves_service(self):
        for n in (1, 2):
            route = self.routes[n - 1]
            self.record(n, route[0] * (23 + 2 * n - len(route)) + route)
        counts = self.summary()["among_matched_replies"]
        self.assertEqual(counts["over"], 2)
        self.assertEqual(counts["moves"], 52)
        self.assertEqual(counts["steps_with_closure"], 0)
        self.assertEqual(counts["extra_moves"], 6)
        self.assertEqual(counts["material_errors"], 1)

    def test_incomplete_and_late(self):
        self.record(1, "ABCDEFGHIJK")
        self.record(2, "ABCDEFGHIJK", late=True)
        summary = self.summary()
        self.assertEqual(
            (summary["unstarted"], summary["late_replies"], summary["matched_replies"]), (6, 1, 1)
        )
        self.assertEqual(summary["among_matched_replies"]["material_errors"], 1)
        self.assertIsNone(summary["both_passed"])
        self.assertIsNone(summary["recurring_material_error"])
        (self.root / "opusmax" / "answer-1.txt").write_text("MOVE REVIEW")
        with self.assertRaises(ValueError):
            self.summary()

    def test_first_visit_deadline(self):
        self.record(1)
        path = self.root / "opusmax" / "receipt-1.json"
        data = path.read_text()
        for hour in ("08:00:00", "08:00:01"):
            row = json.loads(data.replace("T04:01:", "T08:00:"))
            row["start"] = f"2026-12-24T{hour}Z"
            path.write_bytes(canonical(row))
            if hour == "08:00:00":
                self.assertEqual(self.summary()["matched_replies"], 1)
            else:
                with self.assertRaisesRegex(ValueError, "first visit"):
                    self.summary()
