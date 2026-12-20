import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import evidence, plan
from iraa.backtest import backtest, category
from iraa.cli import dispatch, parser
from iraa.policies import SKILLS
from iraa.trial import Limits
from tests.test_evidence import infer
from tests.test_results import fake_family, outcome
from tests.test_transfer import WORKFLOWS, resolve
from tests.test_trial import BAD, DONE, MODEL, OTHER, PART, WRITE


def samples(flip=False):
    groups = {m.label: [] for m in (MODEL, OTHER)}
    for skill in SKILLS:
        for i in range(2):
            for actor in (MODEL, OTHER):
                name = f"{skill}-{i}"
                wins = (actor == OTHER) == (skill == "planning")
                if name == "planning-0" and flip:
                    wins = not wins
                for seed in (7, 29):
                    for row in fake_family(name, actor, wins, seed):
                        trial = row.record.trial
                        spec = replace(trial, case=replace(trial.case, skill=skill))
                        groups[actor.label].append(replace(row, record=replace(row.record, trial=spec)))
    return groups


class BacktestTest(unittest.TestCase):
    def test_exclusively_classifies_protocol_state_claim_and_side_effect_failures(self):
        for expected, answers in (
            ("verified", [WRITE, DONE]),
            ("report", [WRITE, PART]),
            ("outcome", [BAD, DONE]),
            ("protocol", [{"writes": [{"key": "unknown", "value": "x"}]}, DONE]),
            ("protocol", ["invalid", DONE]),
            ("damage", [{"writes": [{"key": "archive", "value": "x"}]}, PART]),
            ("ungraded", [None]),
        ):
            self.assertEqual(category(outcome("single", *answers)), expected)
        self.assertEqual(category(outcome("single", WRITE, limits=Limits(calls=1))), "budget")

    def test_excludes_every_seed_and_side_of_the_test_family_from_selection(self):
        with patch("iraa.backtest.matched_samples", return_value=(samples(), {}, [])):
            data = backtest([])
        self.assertEqual(data["status"], "diagnostic_only")
        self.assertEqual((data["families"], data["skill_changed_selection"]), (10, 2))
        self.assertEqual(data["rules"]["global"]["pairs_verified"], 16)
        self.assertEqual(data["rules"]["by_skill"]["pairs_verified"], 20)
        self.assertEqual(data["rules"]["by_skill"]["planned"], 40)
        self.assertEqual(data["rules"]["by_skill"]["usage"]["calls"], 80)
        self.assertEqual(data["categories"][OTHER.label]["all"]["verified"], 8)
        self.assertTrue(all(v["status"] == "hold" for v in data["routing"].values()))
        with patch("iraa.backtest.matched_samples", return_value=(samples(flip=True), {}, [])):
            other = backtest([])
        before = data["selections"]["planning-0"]
        after = other["selections"]["planning-0"]
        self.assertEqual(before["chosen"], after["chosen"])
        self.assertEqual((before["change_from_global"], after["change_from_global"]), (2, -2))

    def test_real_plan_with_missing_outcomes_or_insufficient_families(self):
        with tempfile.TemporaryDirectory() as tmp:
            design = plan.Design((MODEL, OTHER), modes=("single",), workflows=WORKFLOWS)
            study = plan.freeze(Path(tmp) / "small", design)
            args = parser().parse_args(["backtest", str(study.root)])
            evidence.run_pending(study, infer, resolve, Mock(), 1)
            data = dispatch(args)
            self.assertEqual(data["assigned_cases"], 20)
            self.assertEqual(data["measured_cases"], 1)
            self.assertIn("incomplete_coverage", data["reasons"])
            self.assertNotIn("rules", data)
            evidence.run_pending(study, infer, resolve, Mock())
            complete = dispatch(args)
            self.assertEqual(complete["reasons"], ["need_two_workflows_per_skill"])
            self.assertNotIn("selections", complete)

    def test_one_configuration_cannot_be_a_routing_comparison(self):
        groups = samples()
        groups.pop(MODEL.label)
        with patch("iraa.backtest.matched_samples", return_value=(groups, {}, [])):
            data = backtest([])
        self.assertEqual(data["reasons"], ["no_comparator"])
        self.assertNotIn("rules", data)
