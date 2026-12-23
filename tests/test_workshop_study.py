import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import digest, encode
from iraa.workshop.audit import audit, route
from iraa.workshop.desk import Desk
from iraa.workshop.grading import optimum
from iraa.workshop.journal import submit, write
from iraa.workshop.report import report
from iraa.workshop.study import assignments, measurement, prepare, verify

SEED = 10453


def operate(folder, item, *, retry=False):
    submit(folder, ["start"])
    winner = optimum(item.job.area).choices[0]
    for words in route(Desk(item.job), winner, blind_retry=retry):
        submit(folder, words)


class WorkshopStudyTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "shifts"

    def setup_study(self, settings=("first",), repeats=1):
        planned = prepare(self.root, (SEED,), settings, repeats)
        self.seal = planned["manifest_sha256"]
        _, self.items = verify(self.root, self.seal)
        self.assertEqual(len(self.items), 8 * len(settings) * repeats)

    def record(self, item, **overrides):
        fields: dict = {
            "completed": True,
            "identity_confirmed": True,
            "other_tools": 0,
            "elapsed_ms": 20,
            "output_tokens": 10,
        }
        return measurement(self.root, self.seal, item.key, **(fields | overrides))

    def test_controls_are_checked_on_every_pair(self):
        checked = audit((SEED,))
        self.assertEqual(checked["jobs"], 8)
        self.assertEqual(checked["districts"], 7)
        self.assertEqual(checked["controls"]["exact"], {"pairs": 4, "passed": 8, "lost": 0})
        self.assertEqual(checked["controls"]["blind_retry"], {"pairs": 0, "passed": 0, "lost": 0})
        self.assertLess(checked["controls"]["largest_sum"]["passed"], 8)

    def test_complete_vs_matched_and_repeat_consistency(self):
        self.setup_study(("first", "second"), 2)
        for item in self.items:
            retry = item.setting == "second" and item.trial == 1 and item.change == "receipt"
            operate(self.root / item.key, item, retry=retry)
            if item.setting == "first":
                self.record(item)
        result = report(self.root, self.seal)
        first = result["settings"]["first"]
        second = result["settings"]["second"]
        self.assertTrue(first["matched"])
        self.assertFalse(second["matched"])
        self.assertEqual(first["pairs_every_time"], 4)
        self.assertEqual(second["pairs_every_time"], 3)
        self.assertEqual(first["elapsed_ms"], 320)
        self.assertIsNone(second["elapsed_ms"])
        self.assertEqual(second["trials"]["1"]["totals"]["failures"], {"unsafe": 2})
        self.assertEqual(second["trials"]["2"]["passed"], 4)
        self.assertEqual(result["separation"]["1"]["complete"]["split"], 1)
        self.assertIsNone(result["separation"]["1"]["matched"])
        self.assertEqual(result["separation"]["2"]["complete"]["all"], 4)
        self.assertNotRegex(encode(result), r'"/|\b(?:command|approvals|buses|students|sites|brief|task)\b')
        self.assertEqual(result, report(self.root, self.seal))

    def test_missing_and_incomplete_are_distinct(self):
        self.setup_study()
        record = self.items[0]
        submit(self.root / record.key, ["start"])
        self.record(record, completed=False)
        self.record(self.items[1], identity_confirmed=False)
        self.record(self.items[2], other_tools=1)
        summary = report(self.root, self.seal)["settings"]["first"]
        self.assertEqual(summary["received"], 2)
        self.assertEqual(summary["recorded"], 3)
        self.assertEqual(summary["departures"], 2)
        self.assertEqual(summary["provider_gaps"], 1)
        self.assertEqual(summary["partial"], 1)
        self.assertIsNone(summary["trials"]["1"])
        self.assertFalse(summary["matched"])

    def test_wrong_proofs_fail_closed(self):
        self.setup_study()
        item = self.items[0]
        with self.assertRaisesRegex(ValueError, "unexpected study"):
            report(self.root, "0" * 64)
        with self.assertRaisesRegex(ValueError, "invalid tool"):
            self.record(item, elapsed_ms=True)
        with self.assertRaisesRegex(ValueError, "completion"):
            self.record(item, completed=1)
        self.record(item)
        with self.assertRaises(FileExistsError):
            self.record(item)
        submit(self.root / item.key, ["start"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            report(self.root, self.seal)

    def test_refuse_cross_run_records_and_unexpected_sources(self):
        self.setup_study()
        item = self.items[0]
        self.record(item)
        saved = json.loads((self.root / item.key / "measurement.json").read_bytes())
        write(self.root / self.items[1].key / "measurement.json", saved)
        with self.assertRaisesRegex(ValueError, "does not match"):
            report(self.root, self.seal)
        manifest = json.loads((self.root / "manifest.json").read_bytes())
        manifest["source"].clear()
        second = self.root.parent / "tampered"
        second.mkdir()
        write(second / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "changed"):
            verify(second, digest(manifest))

    def test_duplicate_names_and_seeds_do_not_start_a_study(self):
        for seeds, names, repeats in (
            ((1, 1), ("a",), 1),
            ((1,), ("a", "A"), 1),
            ((1,), ("../first",), 1),
            ((True,), ("first",), 1),
            ((1,), ("first",), 0),
        ):
            with self.assertRaises(ValueError):
                assignments(seeds, names, repeats)
