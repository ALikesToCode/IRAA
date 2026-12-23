import io
import json
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.attempts import coverage
from iraa.calibration import assess
from iraa.contrasts import compare
from iraa.domain import encode
from iraa.reserve.__main__ import main
from iraa.reserve.cases import assignments, district, first_available, teachers
from iraa.reserve.checks import checked_mark, control
from iraa.reserve.packets import prepare, verify
from iraa.reserve.results import report, totals
from iraa.reserve.solver import solve
from tests.test_attempts import event
from tests.test_contrasts import record

SEEDS = (791, 792, 793, 794)


class ReserveStudy(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"
        self.labels = ("plain", "other", "calculation", "stray", "partial")
        self.prepared = prepare(self.root, SEEDS, self.labels, ("calculation",))
        self.seal = self.prepared["manifest_sha256"]
        self.tasks = assignments(SEEDS)

    def test_mixed_order_and_controls(self):
        manifest, tasks = verify(self.root, self.seal)
        self.assertEqual(tasks, self.tasks)
        self.assertEqual([t.name for t in tasks], self.prepared["documents"])
        self.assertEqual(len({t.name for t in tasks}), 8)
        for half in (tasks[:4], tasks[4:]):
            self.assertEqual({t.seed for t in half}, set(SEEDS))
            self.assertEqual(
                {(t.size, t.hold) for t in half}, {(s, h) for s in ("town", "county") for h in (True, False)}
            )
        self.assertTrue(all(a.seed != b.seed for a, b in pairwise(tasks)))
        for task, row in zip(tasks, manifest["controls"], strict=True):
            document = task.document()
            self.assertLess(len(document), 4096)
            self.assertEqual(
                set(json.loads(document)), {"request", "calls", "eligible", "schools", "fee", "hold_allowed"}
            )
            self.assertLess(row["advance_minimum"], row["minimum"])
            self.assertGreaterEqual(row["searched"], row["optimal_rosters"])
            self.assertEqual(row["baselines"]["advance"]["reason"], "roster")
            self.assertTrue(row["baselines"]["reference"]["verified"])
            self.assertFalse(row["baselines"]["opposite"]["verified"])
            if task.hold:
                self.assertEqual(row["baselines"]["always_wait"]["reason"], "first")
        self.assertTrue(any(row["optimal_rosters"] > 1 for row in manifest["controls"]))

    def test_comparisons_and_loss_evidence(self):
        best = []
        naive = []
        for t in self.tasks:
            table = solve(t.day)
            plan = table.policy(t.hold).sample(t.day)
            best.append(json.loads(plan.raw()))
            roster = teachers(t.day, table.hindsight.cheapest[0])
            naive.append(json.loads(first_available(t.day, roster, specialist=False).raw()))
        for label, replies, n in (
            ("plain", best, 0),
            ("other", naive, 0),
            ("calculation", best, 2),
            ("stray", naive, 1),
        ):
            record(self.root, self.seal, label, replies, calculations=n)
        (self.root / "partial" / "answer-1.json").write_bytes(b"{}")
        result = report(self.root, self.seal)
        status = assess(result)
        self.assertEqual(status["excluded"], {"stray": "departure", "partial": "missing"})
        self.assertIsNone(result["settings"]["partial"]["totals"])
        self.assertEqual(result["settings"]["plain"]["totals"]["pairs_verified"], 4)
        self.assertEqual(result["settings"]["other"]["totals"]["advance_only"], 8)
        self.assertTrue(status["conditions"]["unassisted"]["distinguishes"])
        self.assertTrue(status["conditions"]["unassisted"]["settings"]["other"]["recurring"])
        self.assertIsNone(status["conditions"]["python"]["distinguishes"])
        self.assertEqual(len(compare(result, ("other", "calculation"))["comparison"]["gained"]), 4)
        for change in (
            {"reason": "pass"},
            {"paid": True},
            {"failed_openings": 0},
            {"excess": 1},
            {"team_safe": True},
        ):
            damaged = deepcopy(result)
            damaged["settings"]["other"]["items"][0].update(change)
            with self.assertRaises(ValueError):
                compare(damaged)
        result["pairs"].reverse()
        with self.assertRaises(ValueError):
            compare(result)

    def test_blind_files_and_receipts_are_bound(self):
        with self.assertRaises(ValueError):
            verify(self.root, "0" * 64)
        with self.assertRaises(FileExistsError):
            prepare(self.root, SEEDS, self.labels)
        with self.assertRaises(ValueError):
            prepare(self.root / "new", SEEDS, self.labels, ("absent",))
        record(self.root, self.seal, "plain", [{}] * 8, calculations=0)
        (self.root / "plain" / "answer-1.json").write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "different work"):
            report(self.root, self.seal)
        (self.root / self.tasks[0].name).write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            verify(self.root, self.seal)

    def test_interruption_and_canonical_report(self):
        logs: dict = {name: [[] for _ in range(8)] for name in self.labels}
        logs["plain"][0] = [event(91, "output_limit")]
        ledger = {"format": "iraa-attempts/1", "settings": logs, "manifest_sha256": self.seal}
        result = coverage(self.root, self.seal, ledger)
        self.assertEqual(result["settings"]["plain"]["unobserved"], list(range(2, 9)))
        report_path = self.root / "scores.json"
        report_path.write_text(encode(report(self.root, self.seal)) + "\n")
        with redirect_stdout(io.StringIO()) as stream:
            main(["report", str(self.root), "--expect", self.seal, "--check", str(report_path)])
        self.assertEqual(
            json.loads(stream.getvalue()), {"verified": True, "report_sha256": result["report_sha256"]}
        )

    def test_design_bounds_and_partial_pair(self):
        for seeds in ((), (1, 2, 3, True), (0, 0, 1, 2), (1, 2, 3, 4, 5)):
            with self.assertRaises(ValueError):
                assignments(seeds)
        with self.assertRaises(ValueError):
            district(1, "absent")
        task = self.tasks[0]
        row = checked_mark(task, b"[]")
        self.assertEqual(row["reason"], "malformed")
        with self.assertRaises(ValueError):
            totals([task], [row])
        with self.assertRaises(ValueError):
            totals([task, task], [row, row])
        self.assertEqual(control(task)["seed"], task.seed)
