import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import context_screen, evidence, plan, route_trial, transfer
from iraa.dockets import original, samples, study
from iraa.domain import Case, Report, Write
from iraa.environment import Workspace
from iraa.results import assess
from iraa.trial import Capture, Limits, Submission, Trial
from tests.test_evidence import infer
from tests.test_transfer import resolve
from tests.test_trial import MODEL, OTHER


def observation(case: Case, writes=None, report=None):
    ledger = Workspace(case)
    ledger.submit(list(case.alternatives[0]) if writes is None else writes)
    claim = report or (Report("blocked", case.blocker) if case.blocker else Report("done"))
    step = Submission(ledger.view(), ledger.effects, [], claim, reported=True)
    trial = Trial(case, MODEL, "single", 1, Limits())
    return assess(evidence.Record(0, trial, "finished", Capture(case.initial(), [step])))


class ContextScreenTest(unittest.TestCase):
    def test_alternative_rows_and_unseen_control_use_identical_grading(self):
        cases = samples("consent", 1117, 12)
        choices = context_screen.alternatives("consent", 1117, 0, 12)
        self.assertEqual(
            Counter(source for source, _ in choices),
            Counter(background=6, adjacent_file=1, draft=1, older=1, other_office=1, future=1),
        )
        for case in (cases[0], cases[4], cases[6], cases[8], cases[10]):
            self.assertEqual(case.alternatives[0], (Write("edit", "R-183"),))
            other = observation(case, [Write("edit", "R-639")])
            self.assertEqual(context_screen.explain(other, 12), "only_adjacent_file")
            # The right edit to a different file plus a wrong claim cannot count as an exact match.
            mismatch = observation(case, [Write("edit", "R-639")], Report("partial"))
            self.assertEqual(context_screen.explain(mismatch, 12), "no_match")

    def test_ambiguous_approval_and_wrong_report_are_not_traced_to_one_file(self):
        case = samples("review", 1117, 12)[4]
        approval = observation(case, [Write("verdict", "approve")])
        self.assertEqual(context_screen.explain(approval, 12), "multiple_rows")
        partial = observation(case, report=Report("partial"))
        self.assertEqual(context_screen.explain(partial, 12), "report_or_protocol")
        with self.assertRaisesRegex(ValueError, "covered failure"):
            context_screen.explain(observation(case), 12)

    def test_altered_row_cannot_inherit_a_reference_answer(self):
        facts = samples("consent", 1117, 12)[0].facts
        office, file, edition, status, _ = facts["journal"][0]
        with self.assertRaisesRegex(ValueError, "reference case"):
            context_screen._candidate(
                (office, file, edition, status, {"unknown": 1}), facts["lookup"], "consent", 1117
            )

    def test_screen_depends_only_on_training_and_retains_every_failed_view(self):
        train = [observation(original(f, 7, i)) for f in ("consent", "review") for i in (0, 1)]
        train[2] = observation(train[2].record.trial.case, [])
        cases = samples("consent", 1117, 12) + samples("review", 1117, 12)
        rows = [observation(c) for c in cases]
        rows[4] = observation(cases[4], [Write("edit", "R-639")])
        rows[12] = observation(cases[12], [Write("verdict", "approve")])
        groups = context_screen.screen(train, rows, 12)["groups"]
        self.assertEqual(groups["perfect"]["workflows"], ["consent"])
        queue = groups["perfect"]["queue"]
        self.assertEqual((queue["pairs_verified"], queue["pairs"], queue["damage"]), (3, 4, 1))
        self.assertEqual(queue["failure_matches"], {"only_adjacent_file": 1})
        self.assertEqual(
            queue["single_matches"],
            [{"case": "consent~early-1117-0", "source": "adjacent_file", "damage": True, "false_done": True}],
        )
        self.assertEqual(groups["perfect"]["current_gains"], 1)
        self.assertEqual(groups["other"]["current_losses"], 4)
        with self.assertRaisesRegex(ValueError, "all views"):
            context_screen.screen(train, rows[2:], 12)
        rows[0] = replace(rows[0], record=replace(rows[0].record, status="provider_error"))
        self.assertEqual(context_screen.screen(train, rows, 12)["groups"], {})

    def test_replay_binds_manifest_and_withholds_incomplete_measurements(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        actors = (MODEL, OTHER)
        core = plan.freeze(root / "core", plan.Design(actors, ("single",), (2,)))
        evidence.run_pending(core, infer, resolve, Mock())
        field = transfer.freeze(root / "field", core, (5,))
        transfer.run_pending(field, infer, resolve, Mock())
        journal = study.freeze(root / "journal", actors, (8,), 12)
        path = root / "predictions.json"
        args = path, core.root, field.root, [journal.root], OTHER.label
        route_trial.freeze(*args)
        pending = context_screen.audit(*args)
        self.assertEqual(pending["ungraded"], 576)
        self.assertEqual(pending["models"], {})
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed predictions"):
            context_screen.audit(*args)
