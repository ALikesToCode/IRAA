import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.attempts import coverage
from iraa.call_sheet import packets
from iraa.call_sheet.results import report
from iraa.delivery import delivery, main
from iraa.domain import digest, encode
from tests.test_attempts import event
from tests.test_contrasts import record


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "dispatch"
        names = ("returned", "stopped", "unknown", "partial")
        seal = packets.prepare(self.root, (12801,), names)["manifest_sha256"]
        record(self.root, seal, "returned", [{}, {}])
        (self.root / "partial" / "answer-2.json").write_bytes(b"{}")
        limits = [event(5, "provider", False), event(6, "output_limit")]
        limits[1]["outputs"] = None
        ledger = {
            "format": "iraa-attempts/1",
            "manifest_sha256": seal,
            "settings": {
                "returned": [[event(1)], [event(2, "provider", False), event(3)]],
                "stopped": [[event(4, "deadline")], limits],
                "unknown": [[], []],
                "partial": [[event(7, "provider", False)], [event(8)]],
            },
        }
        self.study = report(self.root, seal)
        self.audit = coverage(self.root, seal, ledger)

    def test_retry_counts_the_attempt_twice_and_the_assignment_once(self):
        summary = delivery(self.study, self.audit)
        self.assertEqual(summary["coverage_sha256"], digest(self.audit))
        row = summary["settings"]["returned"]
        self.assertEqual(row["first_replies"], 1)
        self.assertEqual(row["retry_replies"], 1)
        self.assertEqual(row["no_reply"], 0)
        self.assertEqual(row["attempts"], 3)
        self.assertEqual(row["elapsed_ms"], 300)
        self.assertEqual(row["outputs"], 150)
        self.assertEqual(row["procedure"], "matched")
        self.assertNotIn("verified", encode(summary))
        self.assertNotIn("answer_sha256", encode(summary))

    def test_unobserved_and_interrupted_are_distinct_even_after_a_retry(self):
        rows = delivery(self.study, self.audit)["settings"]
        stopped = rows["stopped"]
        self.assertEqual(stopped["no_reply"], 2)
        self.assertEqual(stopped["after_access"], 2)
        self.assertEqual(stopped["retry_replies"], 0)
        self.assertEqual(stopped["interruptions"], {"deadline": 1, "provider": 1, "output_limit": 1})
        self.assertEqual(stopped["attempts"], 3)
        self.assertIsNone(stopped["outputs"])
        self.assertEqual(stopped["elapsed_ms"], 300)
        self.assertEqual(rows["partial"]["first_replies"], 1)
        self.assertEqual(rows["partial"]["no_reply"], 1)
        self.assertEqual(rows["partial"]["after_access"], 0)
        self.assertEqual(rows["unknown"]["unobserved"], 2)
        self.assertEqual(rows["unknown"]["no_reply"], 0)
        self.assertEqual(rows["unknown"]["attempts"], 0)

    def test_reject_mixed_reports_and_inconsistent_counts(self):
        for path, value in [
            ("manifest_sha256", "0" * 64),
            ("report_sha256", "0" * 64),
            ("settings.returned.procedure", "missing"),
            ("settings.returned.answered.attempts", 1),
            ("settings.unknown.unobserved", [1, 1]),
            ("settings.partial.unobserved", [1]),
            ("settings.stopped.stopped.attempts", 2),
            ("settings.stopped.stopped.outputs", 1),
            ("settings.stopped.stopped.elapsed_ms", False),
            ("settings.stopped.assigned", 3),
        ]:
            edited = json.loads(encode(self.audit))
            *keys, last = path.split(".")
            part = edited
            for key in keys:
                part = part[key]
            part[last] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                delivery(self.study, edited)
        del self.audit["settings"]["unknown"]
        with self.assertRaises(ValueError):
            delivery(self.study, self.audit)

    def test_reject_impossible_retries_and_unobserved_overlap(self):
        stops = self.audit["settings"]["stopped"]["interruptions"]
        for index, key, value in [
            (0, "retried", True),
            (1, "accessed", True),
            (1, "retried", False),
            (2, "ordinal", 3),
            (2, "ordinal", True),
            (2, "reason", "answer"),
        ]:
            old = stops[index][key]
            stops[index][key] = value
            with self.subTest(index=index, key=key), self.assertRaises(ValueError):
                delivery(self.study, self.audit)
            stops[index][key] = old

    def test_replay_without_private_files_and_check_exact_bytes(self):
        study, attempts, output = [self.root / name for name in ("study", "attempts", "delivery")]
        study.write_text(encode(self.study))
        attempts.write_text(encode(self.audit))
        args = [str(study), str(attempts)]
        with redirect_stdout(io.StringIO()) as stream:
            main(args)
        output.write_text(stream.getvalue())
        with redirect_stdout(io.StringIO()) as check:
            main([*args, "--check", str(output)])
        self.assertTrue(json.loads(check.getvalue())["verified"])
        output.write_text(output.read_text().strip())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main([*args, "--check", str(output)])
