import io
import json
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import collection, grant, grant_audit, review_budgets, review_holds, review_study
from iraa.domain import digest, encode
from iraa.grant_budget import Budget
from iraa.transport import Output, ProviderError
from tests.test_grant import NAME, response
from tests.test_trial import ACCEPT


class ReviewHoldTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(folder))
        self.root = folder / "held"
        self.actors = (grant.resolve(NAME), grant.resolve("gpt-6-luna@medium"))
        self.plan = review_budgets.freeze(self.root, self.actors, (127,))
        self.answer = Output(encode(ACCEPT), 126, 36, "stop")
        self.outage = Mock(side_effect=ProviderError("unavailable"))

    def record_failure(self, index=0):
        return review_study._record(self.plan, index, self.outage)

    def test_only_later_copies_are_withheld_and_no_outcomes_are_imputed(self):
        failure = self.record_failure()
        source = self.plan.path(0).read_bytes()
        run = Mock(return_value=self.answer)
        receipt = review_holds.collect(self.plan, run, grant.resolve, Mock())
        self.assertEqual((receipt["attempted"], receipt["withheld"], receipt["ungraded"]), (221, 3, 4))
        self.assertEqual(run.call_count, 220)
        self.assertEqual(self.plan.path(0).read_bytes(), source)
        for call in run.call_args_list:
            self.assertNotEqual(digest(call.args[0].context), digest(failure.proposal.public))
        data = json.loads((self.root / "results.json").read_bytes())
        self.assertFalse(data["changes"])
        self.assertEqual(data["coverage"], {"finished": 220, "provider_error": 1, "withheld": 3})
        self.assertTrue(all(not level["comparisons"] for level in data["levels"].values()))
        for hold in data["holds"]:
            self.assertEqual(hold["earlier_failure"], 0)
            self.assertFalse(self.plan.path(hold["withheld"]).exists())
        self.assertFalse((self.root / "receipt.json").exists())
        self.assertEqual(review_holds.verify(self.plan), receipt)
        actual = collection.snapshot(self.root.parent, ["held"], [])["studies"]["counts"]
        self.assertEqual((actual["planned"], actual["graded"], actual["ungraded"]), (224, 220, 4))
        with self.assertRaisesRegex(ValueError, "existing export"):
            review_holds.collect(self.plan, run, grant.resolve, Mock())
        with self.assertRaisesRegex(ValueError, "after export"):
            review_budgets.complete(self.plan, run, grant.resolve, Mock())
        self.assertEqual(run.call_count, 220)

    def test_only_real_requests_enter_the_ledger_and_audit(self):
        with (
            patch("iraa.grant._credential", return_value=b"not-a-live-secret"),
            patch("iraa.grant._send") as send,
        ):
            budget = Budget(self.root.parent)
            budget.initialize()
            send.return_value = (400, b"")
            review_study._record(self.plan, 0, grant.infer)
            send.return_value = response()
            review_holds.collect(self.plan, grant.infer, grant.resolve, Mock())
            self.assertEqual(send.call_count, 221)
        with patch("iraa.grant.preflight") as preflight, redirect_stdout(io.StringIO()):
            self.assertEqual(review_holds.main([str(self.root), "--verify"]), 1)
            preflight.assert_not_called()
        result = grant_audit.reconcile(budget, [self.root])
        self.assertEqual(result["matched_calls"], 220)
        self.assertEqual(result["matched_without_usage"], 1)
        self.assertEqual(result["holds_without_evidence"], 0)
        self.assertEqual(result["no_output_without_hold"], 0)
        self.assertEqual(result["maximum_accounted_tokens"], result["limit"] - result["remaining"])
        self.assertFalse(result["balanced"])
        self.assertEqual(result["studies"][self.plan.sha256]["without_output"], 1)
        self.assertEqual(result["unmatched_usage"] + result["unmatched_evidence"], 0)
        (self.root / review_holds.MARKER).write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            grant_audit.reconcile(budget, [self.root])

    def test_no_unrelated_gap_or_open_reservation_can_be_treated_as_a_hold(self):
        with self.assertRaisesRegex(ValueError, "existing provider error"):
            review_holds.classify(self.plan)
        self.record_failure()
        with self.assertRaisesRegex(ValueError, "missing"):
            review_holds.verify(self.plan)
        self.plan.path(1).write_text("{")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            review_holds.collect(self.plan, Mock(), Mock(), Mock())

    def test_new_incident_stops_collection_and_protects_all_earlier_slots(self):
        self.record_failure()
        with self.assertRaisesRegex(ProviderError, "retained"):
            review_holds.collect(self.plan, self.outage, grant.resolve, Mock())
        self.assertEqual(self.outage.call_count, 2)
        self.assertFalse(self.plan.path(2).exists())
        saved = self.plan.path(1).read_bytes()
        receipt = review_holds.collect(self.plan, Mock(return_value=self.answer), grant.resolve, Mock())
        self.assertEqual(receipt["withheld"], 6)
        self.assertEqual(self.plan.path(1).read_bytes(), saved)

    def test_cannot_remove_an_attempt_from_the_history(self):
        self.record_failure()
        review_holds.collect(self.plan, Mock(return_value=self.answer), grant.resolve, Mock())
        self.plan.path(1).unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            review_holds.verify(self.plan)

    def test_already_attempted_later_copy_is_an_incompatible_study(self):
        item = self.record_failure().proposal
        index = next(i for i, c in enumerate(self.plan.items) if i > 0 and c.public == item.public)
        review_study._record(self.plan, index, Mock(return_value=self.answer))
        with self.assertRaisesRegex(ValueError, "later copy"):
            review_holds.classify(self.plan)
