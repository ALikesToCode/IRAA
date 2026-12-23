import io
import json
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.attempts import coverage, main
from iraa.call_sheet import packets
from iraa.call_sheet.results import report
from iraa.domain import digest, encode
from iraa.recall.packets import prepare as school
from tests.test_contrasts import record


def event(number, stop="answer", accessed=True, reply=b"{}"):
    return {
        "receipt_sha256": digest(["receipt", number]),
        "answer_sha256": sha256(reply).hexdigest() if stop == "answer" else None,
        "accessed": accessed,
        "stop": stop,
        "elapsed_ms": 100,
        "outputs": 50,
    }


class AttemptTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "test"
        self.seal = packets.prepare(self.root, (12801,), ("first", "other"))["manifest_sha256"]
        self.ledger: dict = {
            "format": "iraa-attempts/1",
            "manifest_sha256": self.seal,
            "settings": {"first": [[], []], "other": [[], []]},
        }
        self.slots = self.ledger["settings"]["first"]
        self.base = self.root / "first"

    def audit(self):
        return coverage(self.root, self.seal, self.ledger)["settings"]["first"]

    def test_after_display_interruption_is_missing_not_a_bad_answer(self):
        self.slots[0] = [event(1, "output_limit")]
        self.slots[1] = [event(2, reply=b"broken")]
        (self.base / "answer-2.json").write_bytes(b"broken")
        data = coverage(self.root, self.seal, self.ledger)
        self.assertEqual(data["report_sha256"], digest(report(self.root, self.seal)))
        self.assertEqual(data["settings"]["other"]["unobserved"], [1, 2])
        self.assertNotIn("broken", encode(data))
        self.assertNotIn("receipt_sha256", encode(data))
        row = data["settings"]["first"]
        self.assertEqual(row["answered"]["attempts"], 1)
        self.assertEqual(row["stopped"]["outputs"], 50)
        self.assertEqual(row["unobserved"], [])
        self.assertEqual(row["procedure"], "missing")
        self.assertEqual(
            row["interruptions"],
            [{"ordinal": 1, "reason": "output_limit", "accessed": True, "retried": False}],
        )
        self.assertNotIn("totals", row)

    def test_before_access_retry_keeps_both_measurements(self):
        record(self.root, self.seal, "first", [{}, {}])
        self.slots[0] = [event(1, "provider", False), event(2)]
        self.slots[0][0]["outputs"] = None
        self.slots[1] = [event(3)]
        row = self.audit()
        self.assertEqual(row["procedure"], "matched")
        self.assertEqual(row["answered"]["outputs"], 100)
        self.assertEqual(row["stopped"]["elapsed_ms"], 100)
        self.assertTrue(row["interruptions"][0]["retried"])
        self.assertEqual(row["stopped"]["outputs_missing"], 1)
        self.assertIsNone(row["stopped"]["outputs"])
        self.slots[1][0]["outputs"] += 1
        with self.assertRaisesRegex(ValueError, "measurement"):
            self.audit()
        self.slots[1][0] = event(3, accessed=False)
        with self.assertRaisesRegex(ValueError, "access"):
            self.audit()

    def test_reject_reuse_replacement_and_unplanned_attempts(self):
        for attempts in (
            [event(1, "provider", False), event(1, "provider")],
            [event(1, "provider"), event(2)],
            [event(1, "output_limit", False), event(2)],
            [event(1, "deadline", False), event(2)],
            [event(1), event(2)],
            [event(1, "provider", False), event(2, "provider", False), event(3)],
        ):
            self.slots[0] = attempts
            with self.subTest(attempts=attempts), self.assertRaisesRegex(ValueError, "reused|retry|two"):
                self.audit()

    def test_reject_observations_for_other_work(self):
        self.slots[0] = [event(1)]
        with self.assertRaisesRegex(ValueError, "saved answer"):
            self.audit()
        (self.base / "answer-1.json").write_bytes(b"{}\n")
        with self.assertRaisesRegex(ValueError, "saved answer"):
            self.audit()
        self.slots[0] = [event(1, reply=b"{}\n")]
        (self.base / "answer-3.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "outside"):
            self.audit()

    def test_reject_unbound_or_malformed_ledger(self):
        for bad in (
            {"elapsed_ms": -1},
            {"outputs": False},
            {"accessed": 1},
            {"stop": "unknown"},
            {"answer_sha256": digest([])},
            {"receipt_sha256": "missing"},
            {"comment": "private"},
        ):
            self.slots[0] = [event(1, "provider") | bad]
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.audit()
        self.slots.clear()
        with self.assertRaisesRegex(ValueError, "one slot"):
            self.audit()
        del self.ledger["settings"]["other"]
        with self.assertRaisesRegex(ValueError, "assigned settings"):
            self.audit()
        with self.assertRaisesRegex(ValueError, "different study"):
            coverage(self.root, digest([]), self.ledger)

    def test_recall_views_get_independent_coverage_and_checkable_cli(self):
        root = self.root.parent / "school"
        info = school(root, (13201,), ("trial",))
        seal = info["manifest_sha256"]
        record(root, seal, "trial", [{}] * 4, reads=[[1] * n for _, n in info["documents"]["archive"]])
        ledger = {
            "format": "iraa-attempts/1",
            "manifest_sha256": seal,
            "settings": {"trial": [[event(i)] for i in range(4)], "trial-sheets": [[] for _ in range(4)]},
        }
        path, result = root / "private.json", root / "coverage.json"
        path.write_text(encode(ledger))
        args = [str(root), str(path), "--expect", seal]
        out = io.StringIO()
        with redirect_stdout(out):
            main(args)
        result.write_text(out.getvalue())
        settings = json.loads(out.getvalue())["settings"]
        self.assertEqual(settings["trial"]["assigned"], 4)
        self.assertEqual(settings["trial-sheets"]["unobserved"], [1, 2, 3, 4])
        check = io.StringIO()
        with redirect_stdout(check):
            main([*args, "--check", str(result)])
        self.assertTrue(json.loads(check.getvalue())["verified"])
