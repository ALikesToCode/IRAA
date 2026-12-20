import sqlite3
import tempfile
import unittest
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import patch

from iraa import grant
from iraa.grant_budget import Budget
from iraa.transport import ProviderError
from tests.test_grant import NAME, cli, response


class ReconciliationTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(root))
        self.enterContext(patch("iraa.cli._progress"))
        self.key = self.enterContext(patch.object(grant, "_credential", return_value=b"test-private-value"))
        self.send = self.enterContext(patch.object(grant, "_send", return_value=response()))
        self.budget = Budget(root)
        self.budget.initialize()
        self.flags = ("--model", NAME, "--grant", "--seed", "7")
        self.audit = ("grant-budget", "--audit")

    def test_combined_role_and_repeated_calls_reconcile_offline(self):
        cli("benchmark", "first", *self.flags)
        cli("benchmark", "second", *self.flags)
        self.key.reset_mock()
        self.send.reset_mock()
        result = cli(*self.audit, "first", "second")
        self.assertTrue(result["balanced"])
        self.assertEqual(len(result["studies"]), 4)
        self.assertEqual(result["matched_calls"], 232)
        self.assertIsNone(result["external_fee_usd"])
        self.assertIsNone(cli("report", "first/work")["external_fee_usd"])
        self.assertEqual(result["measured"], 232 * 180)
        self.assertEqual(cli(*self.audit, "first")["unmatched_usage"], 116)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            cli(*self.audit, "first", "first/work")
        self.key.assert_not_called()
        self.send.assert_not_called()

    def test_same_total_with_different_requests_fails(self):
        cli(
            "freeze",
            "work",
            *self.flags,
            "--mode",
            "team",
            "--reviewer",
            "gpt-6-luna@medium",
            "--split",
            "development",
            "--workflow",
            "boundary",
        )
        cli("study", "work", "--grant", "--resume")
        result = cli(*self.audit, "work")
        self.assertTrue(result["balanced"])
        with closing(sqlite3.connect(self.budget.path)) as db, db:
            db.execute("UPDATE calls SET effort='xhigh' WHERE id=1")
        changed = cli(*self.audit, "work")
        self.assertEqual(changed["measured"], result["measured"])
        self.assertFalse(changed["balanced"])
        self.assertEqual((changed["unmatched_usage"], changed["unmatched_evidence"]), (1, 1))

    def test_equal_numbers_of_failed_calls_and_holds_do_not_prove_a_match(self):
        self.send.return_value = (400, b"")
        with self.assertRaises(ProviderError):
            cli("shifts", "failed", *self.flags)
        self.send.return_value = response()
        cli("shifts", "failed", "--grant", "--resume")
        first = cli(*self.audit, "failed")
        self.assertEqual(first["matched_without_usage"], 1)
        with closing(sqlite3.connect(self.budget.path)) as db, db:
            db.execute("UPDATE calls SET effort='medium' WHERE status='http_400'")
        result = cli(*self.audit, "failed")
        self.assertEqual(result["matched_without_usage"], 0)
        self.assertEqual((result["holds_without_evidence"], result["no_output_without_hold"]), (1, 1))
        self.assertEqual(first["held"], result["held"])
        self.assertFalse(result["balanced"])

    def test_incomplete_tampered_or_unsettled_evidence_is_never_balanced(self):
        cli("shifts", "shift", *self.flags, "--limit", "1")
        with self.assertRaisesRegex(ValueError, "unsealed"):
            cli(*self.audit, "shift")
        cli("shifts", "shift", "--grant", "--resume")
        self.assertTrue(cli(*self.audit, "shift")["balanced"])
        self.budget.reserve("unknown", "low")
        report = cli(*self.audit, "shift")
        self.assertFalse(report["balanced"])
        self.assertEqual(report["holds_without_evidence"], 1)
        self.assertEqual(report["matched_without_usage"], 0)
        evidence = Path("shift/trials/000000.jsonl")
        evidence.write_text(evidence.read_text().replace('"output_tokens":50', '"output_tokens":51'))
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            cli(*self.audit, "shift")
