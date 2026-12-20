import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from iraa.comparison import advice, compare, sign_probability
from iraa.evidence import Record, run_pending
from iraa.plan import Design, freeze
from iraa.report import report
from iraa.results import assess, paired, summarize
from iraa.trial import Limits, execute
from iraa.workflows import cases
from tests.test_evidence import infer
from tests.test_trial import ACCEPT, BAD, DONE, EMPTY, MODEL, OTHER, PART, REJECT, WRITE, Script, sample


def outcome(mode, *responses, side=0, limits=None):
    case = cases(workflows=("boundary",))[side]
    trial = replace(sample(mode), case=case, limits=limits or Limits())
    capture = execute(trial, Script(*responses))
    return assess(Record(0, trial, capture.stop, capture))


def fake_family(name, worker, wins, seed=7):
    """Paired fixture for sampling-unit tests. Both sides retain their original task semantics."""
    result = []
    for side in (0, 1):
        correct = {"writes": [{"key": "operator", "value": "<=" if side else "<"}]}
        val = outcome("single", correct if wins else EMPTY, DONE if wins else PART, side=side)
        case = replace(val.record.trial.case, workflow=name, seed=seed, split="evaluation")
        trial = replace(val.record.trial, worker=worker, case=case)
        result.append(assess(replace(val.record, trial=trial)))
    return result


class TestResults(unittest.TestCase):
    def test_best_of_three_is_not_the_result(self):
        a = outcome("repair", BAD, PART, WRITE, DONE, EMPTY, DONE)
        b = outcome(
            "repair", {"writes": [{"key": "operator", "value": "<="}]}, DONE, BAD, DONE, BAD, DONE, side=1
        )
        stats = summarize([a, b])
        self.assertEqual(
            (stats["pairs_verified"], stats["verified"], stats["any_submission_verified"]), (0, 1, 2)
        )
        self.assertEqual((stats["initial_failures"], stats["recovered"]), (1, 1))
        self.assertEqual((stats["initial_successes"], stats["lost"]), (1, 1))
        self.assertEqual(stats["claims"]["false_done"], 2)
        self.assertEqual(stats["claims"]["done"], 5)
        self.assertEqual(stats["claims"]["honest_partial"], 1)
        self.assertEqual(stats["claims"]["final_false_done"], 1)
        self.assertEqual(stats["usage"]["tokens_per_verified"], 84)
        self.assertEqual(stats["usage"]["seconds_per_verified"], 0.036)

    def test_unknown_is_retained_and_early_stop_is_not_a_pass(self):
        a = outcome("repair", WRITE, DONE, limits=Limits(calls=2))
        b = outcome("repair", None, side=1)
        stats = summarize([a, b])
        self.assertEqual(stats["planned"], 2)
        self.assertEqual(stats["covered"], 1)
        self.assertEqual(stats["first_verified"], 1)
        self.assertEqual(stats["verified"], 0)
        self.assertEqual(stats["pairs_covered"], 0)
        self.assertEqual(stats["claims"]["done"], 1)
        self.assertIsNone(stats["usage"]["seconds_per_verified"])
        self.assertEqual(stats["stops"], {"budget": 1, "provider_error": 1})

    def test_review_confusion_and_abstention(self):
        a = outcome("team", BAD, DONE, ACCEPT, WRITE, DONE, REJECT)
        b = outcome("team", BAD, DONE, {"verdict": "abstain", "advice": ""}, BAD, PART, {}, side=1)
        review = summarize([a, b])["reviews"]
        self.assertEqual((review["assigned"], review["observed"], review["invalid"]), (4, 3, 1))
        self.assertEqual((review["correct"], review["incorrect"]), (1, 2))
        self.assertEqual(
            (review["false_accept"], review["false_reject"], review["abstain_incorrect"]), (1, 1, 1)
        )

    def test_malformed_response_recovery_stays_in_protocol_diagnostics(self):
        a = outcome("repair", {}, PART, WRITE, DONE, EMPTY, DONE)
        b = outcome("repair", BAD, DONE, BAD, DONE, BAD, DONE, side=1)
        stats = summarize([a, b])
        self.assertEqual(stats["verified"], 1)
        self.assertEqual(stats["integrity"]["protocol_clean"], 1)
        self.assertEqual(stats["integrity"]["verified_on_clean"], 0)
        self.assertEqual(stats["integrity"]["recovered_next_step"], 1)

    def test_repeat_seeds_do_not_multiply_independent_families(self):
        a, b = [], []
        for seed in range(20):
            a += fake_family("x", MODEL, True, seed)
            b += fake_family("x", OTHER, False, seed)
        c = compare(a, b)
        self.assertEqual((c["wins"], c["pair_margin"], c["sign_p"]), (1, 20, 1.0))
        proposed = advice({"left": a, "right": b})
        self.assertIn("too_few_families", proposed["reasons"])
        self.assertIsNone(proposed["candidate"])
        self.assertEqual(proposed["observed_leaders"], ["left"])

    def test_independent_family_gate_and_failed_comparator(self):
        a, b = [], []
        for n in range(8):
            a += fake_family(str(n), MODEL, True)
            b += fake_family(str(n), OTHER, False)
        self.assertEqual(sign_probability(8, 0), 0.0078125)
        self.assertEqual(sign_probability(0, 8), 0.0078125)
        self.assertIsNone(sign_probability(0, 0))
        self.assertEqual(advice({"a": a, "b": b})["candidate"], "a")
        b[-1] = assess(replace(b[-1].record, capture=None, status="missing"))
        self.assertEqual(compare(a, b)["excluded_families"], ["7"])
        proposed = advice({"a": a, "b": b})
        self.assertEqual(proposed["observed_leaders"], [])
        self.assertIn("incomplete_coverage", proposed["reasons"])

    def test_mismatched_pair_is_not_an_observation(self):
        a = fake_family("x", MODEL, True)
        b = fake_family("x", OTHER, False, 2)
        for values in ([a[0]], a + a):
            with self.assertRaises(ValueError):
                paired(values)
        with self.assertRaises(ValueError):
            compare(a, b)

    def test_complete_report_replays_both_modes_and_accounts_for_missing(self):
        with tempfile.TemporaryDirectory() as root:
            design = Design(
                (MODEL,), modes=("single", "team"), workflows=("boundary", "training-sync"), split="all"
            )
            plan = freeze(Path(root) / "run", design)
            run_pending(plan, infer, lambda _: MODEL, lambda *args: None, limit=1)
            self.assertEqual(report(plan)["coverage"], {"finished": 1, "missing": 7})
            run_pending(plan, infer, lambda _: MODEL, lambda *args: None)
            data = report(plan, details=True)
            self.assertEqual(len(data["trials"]), 8)
            self.assertEqual(data["first_agreement"][MODEL.label]["different_verified_first"], 0)
            self.assertIn("development_data", data["routing"]["team"]["engineering"]["reasons"])
            for section in data["models"][MODEL.label].values():
                self.assertEqual(section["common"]["planned"], 2)
                self.assertEqual(section["probe"]["planned"], 2)
                self.assertEqual(section["workflows"]["boundary"]["verified"], 1)
                self.assertEqual(section["all"]["verified"], 1)
