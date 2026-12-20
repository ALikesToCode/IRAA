import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import grant, grant_counts, grant_record
from iraa.count_budget import CountedBudget
from iraa.dockets import study
from iraa.domain import encode
from iraa.grant_budget import CONTEXT
from tests.test_dockets import ACTOR
from tests.test_grant import response


class GrantRecordTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.key = self.enterContext(patch.object(grant, "_credential", return_value=b"private-test"))
        self.send = self.enterContext(patch.object(grant, "_send", return_value=response()))
        self.budget = CountedBudget(self.root)
        self.budget.initialize()
        self.path = self.root / "runs" / "journal"
        self.spec = study.freeze(self.path, (ACTOR,), (1,), 12, ("review",))

    def test_full_replay_never_contacts_the_provider_and_refuses_overwrite_or_drift(self):
        study.complete(self.spec, grant.infer, grant.resolve, Mock())
        self.send.reset_mock()
        self.key.reset_mock()
        index = Path("records.json")
        create = [str(index), "--record", "journal"]
        self.assertEqual(grant_record.main(create), 0)
        self.assertEqual(grant_record.main([str(index)]), 0)
        self.assertEqual(grant_record.main(create), 2)
        data = json.loads(index.read_text())
        self.assertTrue(data["accounting"]["balanced"])
        self.assertEqual(data["accounting"]["matched_calls"], 24)
        data["accounting"]["measured"] += 1
        index.write_text(encode(data))
        self.assertEqual(grant_record.main([str(index)]), 2)
        self.send.assert_not_called()
        self.key.assert_not_called()

    def test_matched_loss_needs_all_count_proofs_and_is_still_unbalanced(self):
        study.complete(self.spec, grant.infer, grant.resolve, Mock(), limit=1)
        with patch("iraa.grant._send", side_effect=TimeoutError()):
            study.complete(self.spec, grant.infer, grant.resolve, Mock(), limit=1)
        study.complete(self.spec, grant.infer, grant.resolve, Mock())
        previous = grant_record.snapshot(self.root, ["journal"], [])
        self.assertEqual(previous["accounting"]["held"], CONTEXT)
        with patch("iraa.grant_counts._count", return_value=130):
            grant_counts.calibrate(self.budget, self.path, 0)
            grant_counts.measure(self.budget, self.path, 1)
        with self.assertRaisesRegex(ValueError, "missing inputs"):
            grant_record.snapshot(self.root, ["journal"], ["journal:0"])
        result = grant_record.snapshot(self.root, ["journal"], ["journal:0", "journal:1"])
        stats = result["accounting"]
        self.assertEqual(stats["matched_without_usage"], 1)
        self.assertFalse(stats["balanced"])
        self.assertEqual(stats["held"], 128_000 + 130 * 3)
        self.assertEqual(stats["measured"] + stats["held"], stats["maximum_accounted_tokens"])

    def test_path_escape_active_call_and_unmatched_hold_cannot_be_certified(self):
        for names, slots in [
            (["../other"], []),
            (["journal"], ["journal/../journal:0"]),
            (["journal"], ["other:1"]),
            (["journal"], ["journal:0", "journal:0"]),
        ]:
            with self.assertRaises(ValueError):
                grant_record.snapshot(self.root, names, slots)
        study.complete(self.spec, grant.infer, grant.resolve, Mock())
        ticket = self.budget.reserve("unknown", "medium")
        with self.assertRaisesRegex(ValueError, "open reservations"):
            grant_record.snapshot(self.root, ["journal"], [])
        self.budget.hold(ticket, "transport")
        with self.assertRaisesRegex(ValueError, "recorded calls differ"):
            grant_record.snapshot(self.root, ["journal"], [])
