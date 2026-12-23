import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.attempts import coverage
from iraa.contrasts import compare
from iraa.domain import digest, encode
from iraa.mail_merge import packets
from iraa.mail_merge.amendments import FULL, SHORT, SIZES
from iraa.mail_merge.cases import response
from iraa.mail_merge.revisions import assignments, main, prepare, report, verify
from tests.test_attempts import event
from tests.test_contrasts import record

SEEDS = (16001, 16002, 16003)


class RevisionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "study"
        self.labels = ("plain", "calculation", "stale", "partial")
        self.config = prepare(self.root, SEEDS, self.labels, ("calculation", "stale"))
        self.seal = self.config["manifest_sha256"]

    def test_balanced_blind_order_and_verified_controls(self):
        manifest, tasks = verify(self.root, self.seal)
        self.assertEqual(self.config["documents"], [t.name for t in tasks])
        for half in (tasks[:3], tasks[3:]):
            self.assertEqual({t.job.signed for t in half}, {False, True})
            self.assertEqual({t.seed for t in half}, set(SEEDS))
        for t, row in zip(tasks, manifest["controls"], strict=True):
            self.assertNotEqual(
                t.name, packets.Assignment(t.seed, t.size, t.draw, t.job, t.constructed, t.opposite).name
            )
            self.assertEqual((row["slots"], row["size"]), SIZES[t.size])
            self.assertEqual(row["anchors"], row["slots"])
            self.assertTrue(SHORT < row["choices"] <= FULL)
            self.assertTrue(row["constructed"]["verified"] and row["independent"]["verified"])
            self.assertTrue(row["opposite_signature"]["preview"])
            for key in ("complements", "without_complements", "largest_first", "opposite_signature"):
                self.assertFalse(row[key]["verified"])
            public = json.loads((self.root / t.name).read_bytes())
            self.assertEqual(
                set(public), {"request", "register", "preview", "supplement", "programs", "schools", "slots"}
            )

    def test_calculation_condition_and_delivery_errors(self):
        tasks = assignments(SEEDS)
        exact = [json.loads(response(t.constructed)) for t in tasks]
        stale = [json.loads(response(t.opposite)) for t in tasks]
        record(self.root, self.seal, "plain", exact, calculations=0)
        record(self.root, self.seal, "calculation", exact, calculations=1)
        record(self.root, self.seal, "stale", stale, calculations=0)
        (self.root / "partial" / "answer-1.json").write_bytes(b"{}")
        result = report(self.root, self.seal)
        contrast = compare(result)
        self.assertEqual(contrast["primary"]["split"], ["16001/13", "16002/17", "16003/21"])
        self.assertEqual(contrast["settings"]["stale"]["loss_seeds"], list(SEEDS))
        self.assertIsNone(contrast["unassisted"])
        self.assertEqual(contrast["excluded"], {"partial": "missing"})
        self.assertIsNone(result["settings"]["partial"]["totals"])
        self.assertEqual(result["settings"]["stale"]["totals"]["preview_only"], 6)
        result["format"] = "iraa-mail-merge-results/1"
        with self.assertRaisesRegex(ValueError, "mail merge assignment"):
            compare(result)

    def test_inputs_and_verifiers_bound_to_seal(self):
        with self.assertRaises(ValueError):
            packets.verify(self.root, self.seal)
        with self.assertRaises(ValueError):
            verify(self.root, "bad")
        path = self.root / self.config["documents"][0]
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "register or verifier"):
            report(self.root, self.seal)
        with self.assertRaises(FileExistsError):
            prepare(self.root, SEEDS, self.labels)

    def test_setting_validation_before_creating_folder(self):
        target = self.root / "other"
        for seeds in (SEEDS[:2], (True, 2, 3), (1, 2, 1)):
            with self.assertRaises(ValueError):
                assignments(seeds)
        for labels, assisted in ((("a", "A"), ()), (("a",), ("b",)), (("a",), ("a", "a"))):
            with self.assertRaises(ValueError):
                prepare(target, SEEDS, labels, assisted)
        self.assertFalse(target.exists())

    def test_attempt_ledger_and_canonical_report(self):
        logs: dict = {x: [[] for _ in range(6)] for x in self.labels}
        logs["plain"][0] = [event(1, "output_limit")]
        ledger = {"format": "iraa-attempts/1", "manifest_sha256": self.seal, "settings": logs}
        data = coverage(self.root, self.seal, ledger)
        result = report(self.root, self.seal)
        self.assertEqual(data["report_sha256"], digest(result))
        self.assertEqual(data["settings"]["plain"]["unobserved"], [2, 3, 4, 5, 6])
        self.assertNotIn("receipt_sha256", encode(data))
        path = self.root / "scores.json"
        path.write_text(encode(result) + "\n")
        with redirect_stdout(io.StringIO()) as stream:
            main(["report", str(self.root), "--expect", self.seal, "--check", str(path)])
        self.assertEqual(json.loads(stream.getvalue()), {"verified": True, "report_sha256": digest(result)})
