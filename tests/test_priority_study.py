import io
import json
import unittest
from contextlib import redirect_stdout
from itertools import pairwise
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch

from iraa.calculation_receipt import procedure
from iraa.domain import encode
from iraa.priority.__main__ import main
from iraa.priority.cases import SIZES, _revision, assignments, pair
from iraa.priority.checks import prove
from iraa.priority.desk import District, Repair
from iraa.priority.mark import best, mark, winners
from iraa.priority.packets import prepare, verify
from iraa.priority.results import check_item, report, totals
from tests.test_contrasts import record

SEEDS = (13, 12, 11, 10)


def tiny(seed, size):
    def district(b):
        rows = ("A", b, "AC", "ACD", "BCD")
        k = seed % 5
        return District(4, rows[k:] + rows[:k], 3)

    return 1, district("B"), district("BC")


class PriorityStudy(unittest.TestCase):
    def setUp(self):
        # Keep the complete file, scoring and evidence paths. Use small,
        # exhaustive classroom districts in place of the long random draw.
        self.enterContext(patch.dict(SIZES, town=(4, 5, 3), county=(4, 5, 3)))
        self.enterContext(patch("iraa.priority.cases.pair", tiny))
        self.enterContext(patch("iraa.priority.checks.pair", tiny))
        self.root = Path(self.enterContext(TemporaryDirectory())) / "study"
        self.labels = ("plain", "other", "calculator", "assist", "stray", "partial")
        self.created = prepare(self.root, SEEDS, self.labels, ("calculator", "assist"))
        self.seal = self.created["manifest_sha256"]
        self.tasks = assignments(SEEDS)
        self.good = [json.loads(best(t.day).raw()) for t in self.tasks]
        self.bad = [{**r, "priority": "ABCD"} for r in self.good]

    def test_one_edit_breaks_all_old_orders_and_accepts_tied_repairs(self):
        _, old, new = tiny(10, "town")
        self.assertEqual(_revision(old, Random(33)), new)
        self.assertTrue(set(winners(old)).isdisjoint(winners(new)))
        day = District(4, ("A", "B", "C", "AD"), 3)
        self.assertGreater(prove(day)["optimal"], 1)
        for p in ("BCDA", "BDAC", "DABC"):
            self.assertTrue(mark(day, Repair("da", p).raw())["verified"])

    def test_balanced_order_and_replay(self):
        manifest, tasks = verify(self.root, self.seal)
        self.assertEqual([t.name for t in tasks], self.created["documents"])
        self.assertTrue(all(x.seed != y.seed for x, y in pairwise(tasks)))
        for half in (tasks[:4], tasks[4:]):
            self.assertEqual({t.seed for t in half}, set(SEEDS))
            self.assertEqual(
                {(t.size, t.added) for t in half}, {(s, r) for s in SIZES for r in (True, False)}
            )
        for task, control in zip(tasks, manifest["controls"], strict=True):
            self.assertLess(len(task.document()), 4096)
            self.assertNotIn("seed", json.loads(task.document()))
            self.assertEqual(control["orders"], 60)
            self.assertEqual(control["permutations"], 24)
            self.assertEqual(control["safe"], 1 if task.added else 2)
            self.assertEqual(control["optimal"], 1)
            self.assertTrue(control["baselines"]["reference"]["verified"])
            self.assertTrue(check_item(control, control["baselines"]["other_version"]))
            self.assertTrue(check_item(control, control["baselines"]["alphabetical"]))

    def test_receipts_and_partial_packets(self):
        record(self.root, self.seal, "plain", self.good, calculations=0)
        record(self.root, self.seal, "calculator", self.bad, calculations=2)
        record(self.root, self.seal, "stray", self.good, calculations=1)
        record(self.root, self.seal, "assist", self.good, calculations=1, reads=[2] * 7 + [3])
        (self.root / "partial" / "answer-4.json").write_bytes(b"null")
        rows = report(self.root, self.seal)["settings"]
        self.assertEqual(rows["plain"]["totals"]["pairs_verified"], 4)
        self.assertEqual(rows["calculator"]["totals"]["seeds_with_loss"], 4)
        self.assertEqual(rows["calculator"]["totals"]["correct_examples"], 8)
        self.assertEqual(rows["calculator"]["totals"]["safe"], 0)
        self.assertEqual(rows["calculator"]["procedure"], "matched")
        self.assertEqual(rows["stray"]["procedure"], "departure")
        self.assertEqual(rows["assist"]["procedure"], "departure")
        self.assertEqual(rows["partial"]["received"], 1)
        self.assertIsNone(rows["partial"]["totals"])
        self.assertNotIn("items", rows["partial"])
        (self.root / "plain" / "answer-4.json").write_bytes(b"null")
        with self.assertRaises(ValueError):
            report(self.root, self.seal)

    def test_inconsistent_counts_and_evidence(self):
        controls = report(self.root, self.seal)["controls"]
        c = controls[0]
        valid = c["baselines"]["reference"]
        invalid = c["baselines"]["other_version"]
        for row, edits in (
            (valid, ({"minimum": True}, {"changes": 0}, {"verified": 0}, {"example": False}, {"excess": -2})),
            (invalid, ({"lost": 0}, {"lost": 61}, {"lost": True}, {"excess": 0}, {"reason": "malformed"})),
        ):
            for edit in edits:
                with self.assertRaises(ValueError):
                    check_item(c, {**row, **edit})
        with self.assertRaises(ValueError):
            totals(self.tasks[:4], [valid] * 4)
        with self.assertRaises(ValueError):
            totals(self.tasks * 2, [valid] * 16)
        with self.assertRaises(ValueError):
            procedure(self.root / "proof", {"items": []}, assisted=False, max_reads=2)

    def test_refuse_aliases_changed_briefs_and_partial_receipts(self):
        path = self.root / self.tasks[0].name
        with self.assertRaises(ValueError):
            verify(self.root, "0" * 64)
        (self.root / "plain" / "measurement.json").write_text("{}")
        with self.assertRaises(ValueError):
            report(self.root, self.seal)
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            verify(self.root, self.seal)
        alias = self.root.parent / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(ValueError):
            verify(alias, self.seal)

    def test_require_distinct_assignments_and_known_participants(self):
        for seeds in ((1, 2, 3, 3), (1, 2, 3, True), (1, 2, 3)):
            with self.assertRaises(ValueError):
                assignments(seeds)
        for labels, calc in ((("x", "X"), ()), (("x",), ("y",)), (("x",), ("x", "x"))):
            with self.assertRaises(ValueError):
                prepare(self.root, SEEDS, labels, calc)
        with self.assertRaises(ValueError):
            pair(0, "unknown")
        with self.assertRaises(FileExistsError):
            prepare(self.root, SEEDS, self.labels)

    def test_cli_scores_and_checks_exact_bytes(self):
        stream = io.StringIO()
        args = ["report", str(self.root), "--expect", self.seal]
        with redirect_stdout(stream):
            main(args)
        saved = self.root / "summary.json"
        saved.write_text(stream.getvalue())
        self.assertEqual(saved.read_text(), encode(report(self.root, self.seal)) + "\n")
        with redirect_stdout(io.StringIO()) as checked:
            main([*args, "--check", str(saved)])
        self.assertTrue(json.loads(checked.getvalue())["verified"])
