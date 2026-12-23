import io
import json
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.attempts import coverage
from iraa.domain import digest, encode
from iraa.mail_merge.__main__ import main
from iraa.mail_merge.cases import response
from iraa.mail_merge.packets import assignments, prepare, verify
from iraa.mail_merge.results import report

SEEDS = (14201, 14202, 14203)


class MailPacketTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "test"
        self.names = ("raw", "assisted", "stale", "missing")
        seal = prepare(self.root, SEEDS, self.names, ("assisted",))
        self.seal = seal["manifest_sha256"]
        self.files = seal["documents"]
        self.tasks = assignments(SEEDS)

    def submit(self, name="raw", *, opposite=False, measure=True, **kw):
        folder = self.root / name
        hashes = []
        for i, t in enumerate(self.tasks, 1):
            raw = response(t.opposite if opposite else t.constructed)
            (folder / f"answer-{i}.json").write_bytes(raw)
            hashes.append(sha256(raw).hexdigest())
        if measure:
            fields = {
                "reads": [1] * 6,
                "calculations": [0] * 6,
                "other_tools": [0] * 6,
                "elapsed_ms": [100] * 6,
                "outputs": [50] * 6,
                "setting": name,
                "identity_confirmed": True,
                "manifest_sha256": self.seal,
                "response_sha256": hashes,
                **kw,
            }
            (folder / "measurement.json").write_text(encode(fields) + "\n")

    def test_blinding_and_controls(self):
        manifest, tasks = verify(self.root, self.seal)
        self.assertEqual([t.name for t in tasks], self.files)
        for half in (tasks[:3], tasks[3:]):
            self.assertEqual({t.seed for t in half}, set(SEEDS))
            for t in half:
                doc = json.loads((self.root / t.name).read_bytes())
                self.assertEqual(
                    set(doc), {"schools", "programs", "slots", "request", "supplement", "register", "preview"}
                )
                self.assertRegex(t.name, r"^[a-f0-9]{16}\.json$")
        for control in manifest["controls"]:
            self.assertTrue(control["constructed"]["verified"] and control["independent"]["verified"])
            self.assertFalse(control["largest_first"]["verified"])
            self.assertTrue(control["opposite_signature"]["preview"])
            self.assertFalse(control["opposite_signature"]["verified"])

    def test_split_within_procedure_and_stale_rules(self):
        self.submit()
        self.submit("stale", opposite=True)
        self.submit("assisted", calculations=[2] * 6)
        result = report(self.root, self.seal)
        self.assertEqual(
            result["arms"],
            {
                "unassisted": {"matched": 2, "split_pairs": [True] * 3},
                "python": {"matched": 1, "split_pairs": None},
            },
        )
        self.assertEqual(result["settings"]["raw"]["totals"]["pairs"], 3)
        self.assertEqual(result["settings"]["assisted"]["totals"]["pairs"], 3)
        counts = result["settings"]["stale"]["totals"]
        self.assertEqual((counts["exact"], counts["preview_only"], counts["affected_registers"]), (0, 6, 3))
        self.assertEqual(counts["registers_by_error"], {"omitted": 3, "unauthorized": 3, "duplicates": 0})
        self.assertIsNone(result["settings"]["missing"]["totals"])

    def test_departures_keep_diagnostics(self):
        self.submit(calculations=[1] * 6)
        self.submit("assisted", other_tools=[0, 1, 0, 0, 0, 0])
        self.submit("stale", reads=[1, 1, 1, 1, 3, 1])
        self.submit("missing", measure=False)
        result = report(self.root, self.seal)
        self.assertTrue(
            all(arm["matched"] == 0 and arm["split_pairs"] is None for arm in result["arms"].values())
        )
        self.assertEqual(
            [result["settings"][k]["procedure"] for k in self.names], ["departure"] * 3 + ["unrecorded"]
        )
        self.assertEqual(result["settings"]["raw"]["totals"]["exact"], 6)

    def test_malformed_replies_and_missing_files(self):
        self.submit(measure=False)
        (self.root / "raw" / "answer-2.json").write_bytes(b"{}")
        (self.root / "raw" / "answer-4.json").write_bytes(response((("A", "a"),) * 10))
        (self.root / "missing" / "answer-6.json").write_bytes(b"{}")
        result = report(self.root, self.seal)["settings"]
        counts = result["raw"]["totals"]
        self.assertEqual((counts["substantive"], counts["over_limit"], counts["malformed"]), (0, 1, 1))
        self.assertEqual(result["missing"]["received"], 1)
        self.assertIsNone(result["missing"]["totals"])
        (self.root / "missing" / "measurement.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "without all"):
            report(self.root, self.seal)

    def test_no_receipt_substitution(self):
        for fields in (
            {"reads": [True] * 6},
            {"response_sha256": ["a" * 64] * 6},
            {"outputs": [1]},
            {"identity_confirmed": 1},
        ):
            self.submit(**fields)
            with self.assertRaises(ValueError):
                report(self.root, self.seal)
        self.submit()
        (self.root / "raw" / "answer-2.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "different work"):
            report(self.root, self.seal)

    def test_sealed_inputs_and_settings(self):
        for seeds in [(1, 2, 2), (1, 2), (1, 2, False)]:
            with self.assertRaises(ValueError):
                assignments(seeds)
        with self.assertRaises(ValueError):
            prepare(self.root / "bad", SEEDS, ("raw",), ("other",))
        with self.assertRaises(ValueError):
            prepare(self.root / "bad", SEEDS, ("../bad",))
        with self.assertRaises(FileExistsError):
            prepare(self.root, SEEDS, self.names)
        with self.assertRaises(ValueError):
            report(self.root, "0" * 64)
        file = self.root / self.files[0]
        file.write_bytes(file.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            verify(self.root, self.seal)

    def test_attempts_and_cli(self):
        ledger = {
            "format": "iraa-attempts/1",
            "manifest_sha256": self.seal,
            "settings": {k: [[] for _ in range(6)] for k in self.names},
        }
        audit = coverage(self.root, self.seal, ledger)
        self.assertEqual(audit["settings"]["raw"]["unobserved"], list(range(1, 7)))
        expected = report(self.root, self.seal)
        path = self.root / "expected.json"
        path.write_text(encode(expected) + "\n")
        output = io.StringIO()
        with redirect_stdout(output):
            main(["report", str(self.root), "--expect", self.seal, "--check", str(path)])
        self.assertEqual(json.loads(output.getvalue()), {"report_sha256": digest(expected), "verified": True})
