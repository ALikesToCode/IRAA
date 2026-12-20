import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import dispatch_checks, form_study, shifts
from iraa.domain import encode
from iraa.shifts import Job, Seat, Shift
from iraa.transport import ProviderError
from tests.test_forms import reference
from tests.test_transfer import resolve
from tests.test_trial import MODEL


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.seats = (
            Seat("A", "routine", 24, 3, 0, 10),
            Seat("B", "routine", 16, 1, 0, 2),
            Seat("C", "fallback", 24, 0, 0, 8),
        )

    def test_accounting_allows_wrong_tiers_self_review_and_expired_seats(self):
        shift = Shift(self.seats, (Job("hard", 4), Job("review", 1, 1)))
        for path, closing, minute in (("AC", "20,16,23", 1), ("CC", "24,16,19", 2), ("CB", "24,15,20", 2)):
            audit = dispatch_checks.inspect(shift, path, closing)
            self.assertTrue(audit.accounted)
            self.assertFalse(audit.eligible)
            self.assertEqual((audit.first_error, audit.minute), ("ineligible", minute))
        self.assertFalse(dispatch_checks.inspect(shift, "-A", "23,16,24").eligible)

    def test_eligible_only_cannot_enforce_preference_or_holds(self):
        shift = Shift(self.seats, (Job("light", 1),))
        for path, closing in (("A", "23,16,24"), ("C", "24,16,23"), ("-", "24,16,24")):
            audit = dispatch_checks.inspect(shift, path, closing)
            self.assertTrue(audit.accounted and audit.eligible)
            self.assertFalse(audit.ordered)
        self.assertTrue(dispatch_checks.inspect(shift, "B", "24,15,24").ordered)

    def test_bad_path_bad_accounts_and_negative_balances(self):
        shift = Shift(self.seats, (Job("light", 17),))
        for path, closing in (("Z", "7,16,24"), ("AB", "7,16,24"), ("A", "07,16,24"), ("A", "7,16")):
            self.assertFalse(dispatch_checks.inspect(shift, path, closing).readable)
        self.assertFalse(dispatch_checks.inspect(shift, "B", "24,-1,24").accounted)
        self.assertFalse(dispatch_checks.inspect(shift, "A", "7,16,23").accounted)

    def test_independent_order_matches_all_reference_plans(self):
        for seed in range(20):
            for contrast in shifts.CONTRASTS:
                for shift in shifts.twins(seed, contrast):
                    forecast = shifts.simulate(shift)
                    audit = dispatch_checks.inspect(shift, forecast.trace, forecast.balances)
                    self.assertEqual(audit, dispatch_checks.Replay(True, True, True, True))


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "test"
        self.study = form_study.freeze(self.root, (MODEL,), (1217,))
        self.reference = reference(self.study.design.items())

    def test_correct_paths_cannot_hide_a_forbidden_action(self):
        def dispatch(req, deadline):
            out = self.reference(req, deadline)
            if req.stage != "write":
                return out
            payload = json.loads(out.text)
            payload["writes"].append({"key": "dispatch", "value": "now"})
            return replace(out, text=encode(payload))

        form_study.complete(self.study, dispatch, resolve, Mock())
        report = dispatch_checks.analyze(self.root)
        for rule, counts in report["all"]["checks"].items():
            self.assertEqual(counts["wrong"], 0 if rule == "history" else 60)
            self.assertEqual(counts["valid_held"], 0)
        self.assertEqual(report["models"][MODEL.label]["forms"]["explicit"]["verified"], 0)

    def test_correct_plans_pass_and_receipt_must_match(self):
        form_study.complete(self.study, self.reference, resolve, Mock())
        report = dispatch_checks.analyze(self.root)
        self.assertEqual(len(report["observations"]), 60)
        for counts in report["all"]["checks"].values():
            self.assertEqual(counts, {"accepted": 60, "wrong": 0, "valid_held": 0})
        with (self.root / "receipt.json").open("a") as stream:
            stream.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            dispatch_checks.analyze(self.root)

    def test_ungraded_suppresses_results(self):
        with self.assertRaises(ProviderError):
            form_study.complete(self.study, Mock(side_effect=ProviderError("down")), resolve, Mock())
        form_study.complete(self.study, self.reference, resolve, Mock())
        report = dispatch_checks.analyze(self.root)
        self.assertIsNone(report["all"])
        group = report["models"][MODEL.label]
        self.assertIsNone(group["all"])
        gap = report["observations"][0]
        self.assertFalse(gap["covered"])
        self.assertNotIn("accepted", gap)
        self.assertIsNone(group["forms"][gap["form"]])
        self.assertEqual(sum(s["verified"] for s in group["forms"].values() if s), 48)
        self.assertEqual(len(report["observations"]), 60)
