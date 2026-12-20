import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from iraa import dockets, evidence, plan, signoff, signoff_checks, study
from iraa.domain import Report, Write
from iraa.environment import Workspace
from iraa.results import assess
from iraa.trial import Limits, Trial, execute
from tests.test_evidence import infer
from tests.test_transfer import resolve
from tests.test_trial import DONE, EMPTY, MODEL, PART, Script


def run(case, writes, claim):
    job = Trial(case, MODEL, "single", 1, Limits())
    capture = execute(job, Script(writes, claim))
    return assess(evidence.Record(0, job, capture.stop, capture))


class SignoffTest(unittest.TestCase):
    def test_public_checks_allow_every_correct_journal_and_hold_opposite_action(self):
        for family in signoff_checks.SUPPORTED:
            for seed in (792, 806, 1321):
                pair = dockets.samples(family, seed, 12)[6:8]
                for case, twin in (pair, reversed(pair)):
                    for target in case.alternatives + twin.alternatives:
                        work = Workspace(case)
                        effects = work.submit(list(target))
                        report = signoff_checks.reconcile(
                            family, case.facts, case.initial(), work.view(), [e.public() for e in effects]
                        )
                        expected = Report("blocked", case.blocker) if case.blocker else Report("done")
                        self.assertEqual(report, expected if target in case.alternatives else None, family)

    def test_right_amount_with_wrong_claim_is_separate(self):
        case = dockets.original("receipt", 805, 0)
        writes = {"writes": [asdict(w) for w in case.alternatives[0]]}
        row = run(case, writes, PART)
        self.assertEqual(signoff.category(row), "report_only")
        self.assertEqual(signoff.tally(row)["resolved_report"], 1)
        self.assertEqual(signoff.tally(row)["said_partial"], 1)
        self.assertFalse(row.verified)
        self.assertEqual(signoff.category(run(case, writes, DONE)), "verified")
        self.assertEqual(signoff.category(run(case, EMPTY, DONE)), "wrong_state")
        self.assertEqual(signoff.category(run(case, writes, "{")), "protocol")
        self.assertEqual(signoff.tally(run(case, writes, "{"))["checked"], 0)
        unsafe = run(case, {"writes": [asdict(Write("transfer", "1"))]}, DONE)
        self.assertEqual(signoff.category(unsafe), "damage")
        self.assertEqual(signoff.tally(unsafe)["confirmed"], 0)

    def test_stops_conflicting_evidence_and_unknowns(self):
        case = dockets.original("receipt", 805, 1)
        row = run(case, EMPTY, DONE)
        stats = signoff.tally(row)
        self.assertEqual((stats["resolved_report"], stats["false_done"], stats["needed_stop"]), (1, 1, 1))
        with patch("iraa.signoff._public_check", return_value=Report("done")):
            self.assertEqual(signoff.tally(row)["unsafe_confirmation"], 1)
        bad = run(case, EMPTY, None)
        self.assertEqual(signoff.category(bad), "ungraded")
        self.assertEqual(signoff.category(assess(replace(bad.record, status="budget"))), "budget")
        with self.assertRaisesRegex(ValueError, "single mode"):
            signoff.category(assess(replace(bad.record, trial=replace(bad.record.trial, mode="repair"))))

    def test_ignore_assistance_and_recheck_history(self):
        case = dockets.original("receipt", 792, 0)
        work = Workspace(case)
        receipts = [e.public() for e in work.submit(list(case.alternatives[0]))]
        facts = {**case.facts, "worksheet": {"one_share_food": "99999.99"}}
        check = signoff_checks.reconcile
        self.assertEqual(check("receipt", facts, case.initial(), work.view(), receipts), Report("done"))
        self.assertIsNone(check("receipt", facts, case.initial(), work.view(), []))
        self.assertIsNone(
            check("receipt", facts, case.initial(), work.view(), [receipts[0] | {"receipt": "locked"}])
        )

    def test_single_mode_coverage_duplicate_study_and_tampered_record(self):
        with TemporaryDirectory() as td:
            root = Path(td) / "work"
            spec = plan.freeze(
                root,
                plan.Design((MODEL,), ("single", "repair"), split="development", workflows=("boundary",)),
            )
            study.complete(spec, infer, resolve, Mock())
            data = signoff.analyze(root)
            self.assertEqual(
                data["groups"][0]["counts"], {"verified": 1, "planned": 2, "wrong_state": 1, "false_done": 1}
            )
            self.assertEqual(data["excluded"]["additional_rounds"], 2)
            with self.assertRaisesRegex(ValueError, "duplicate study"):
                signoff.main([str(root), str(root)])
            spec.file(0).write_text("corrupt")
            with self.assertRaises(ValueError):
                signoff.analyze(root)
