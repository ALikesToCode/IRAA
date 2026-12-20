import tempfile
import unittest
from dataclasses import replace
from itertools import product
from pathlib import Path
from unittest.mock import Mock

from iraa import agreement, evidence, grant
from iraa.dockets import study
from iraa.domain import Report, Write
from iraa.environment import Effect
from iraa.results import assess
from iraa.trial import Capture, Limits, Submission, Trial
from tests.test_dockets import solve
from tests.test_trial import CASE, MODEL


def record(value="<", status="done"):
    effect = Effect(Write("operator", value), "stored", True)
    submission = Submission({"operator": [value]}, [effect], [], Report(status), reported=True)
    return evidence.Record(
        1, Trial(CASE, MODEL, "single", 1, Limits()), "finished", Capture({}, [submission])
    )


class AgreementTest(unittest.TestCase):
    def test_checks_every_write_even_when_restored(self):
        item = record()
        first = agreement.proposal(item)
        self.assertIsNotNone(first)
        s = item.capture.submissions[0]
        second = Effect(Write("other", "a"), "stored", True)
        s.effects.append(second)
        another = agreement.proposal(item)
        self.assertNotEqual(first, another)
        s.effects.reverse()
        self.assertEqual(another, agreement.proposal(item))
        s.effects.insert(0, replace(second, write=Write("other", "b")))
        self.assertNotEqual(another, agreement.proposal(item))
        s.effects.reverse()
        self.assertNotEqual(another, agreement.proposal(item))

    def test_no_vote_is_not_agreement(self):
        item = record()
        self.assertIsNone(agreement.proposal(replace(item, status="budget")))
        s = item.capture.submissions[0]
        for claim in (None, Report("blocked", "reason"), Report("done", "reason"), Report("partial")):
            s.report = claim
            self.assertIsNone(agreement.proposal(item))
        s.effects.clear()
        s.report = Report("blocked", "missing")
        self.assertIsNotNone(agreement.proposal(item))
        s.effects.append(Effect(Write("locked", "1"), "locked", False))
        s.report = Report("done")
        self.assertIsNone(agreement.proposal(item))
        s.effects.clear()
        s.errors.append("bad write")
        self.assertIsNone(agreement.proposal(item))
        decision = agreement.decide({"a": item, "b": item}, ("a", "b"), 2)
        self.assertIsNone(decision.selected)
        self.assertEqual(decision.used, ("a",))

    def test_early_stop_always_matches_the_full_vote(self):
        choices = {"A": record("<"), "B": record(">"), "C": record("~"), "-": record(status="partial")}
        for order, threshold in agreement.RULES.values():
            for answers in product(choices, repeat=len(order)):
                records = {key: choices[answer] for key, answer in zip(order, answers, strict=True)}
                expected = next(
                    (
                        key
                        for key, v in zip(order, answers, strict=True)
                        if v != "-" and answers.count(v) >= threshold
                    ),
                    None,
                )
                decision = agreement.decide(records, order, threshold)
                self.assertEqual(decision.selected, expected)
                self.assertEqual(decision.used, order[: len(decision.used)])
        with self.assertRaisesRegex(ValueError, "distinct"):
            agreement.decide({}, ("a", "a"), 2)
        with self.assertRaisesRegex(ValueError, "majority"):
            agreement.decide({}, ("a", "b"), 1)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "journal"
        actors = tuple(grant.resolve(f"gpt-6-luna@{effort}") for effort in grant.EFFORTS)
        self.spec = study.freeze(self.root, actors, (19,), 12, ("review",))

    def test_replay_cost_and_missing_observations(self):
        self.assertEqual(agreement.report(self.root)["rules"], {})
        study.complete(self.spec, solve, grant.resolve, Mock())
        values = agreement.report(self.root)
        self.assertEqual(values["coverage"], {"finished": 60})
        for name, n in (("high", 1), ("two", 2), ("majority", 2), ("unanimous", 3), ("five", 3)):
            s = values["rules"][name]["all"]
            self.assertEqual((s["passed"], s["released"], s["held"], s["damage"]), (1, 12, 0, 0))
            self.assertEqual((s["workers"], s["calls"], s["tokens"]), (12 * n, 24 * n, 24 * n * 18))
        self.assertEqual(values["high_twice_middle"]["calls"], 8)
        rows = [assess(row) for row in evidence.records(self.spec)]
        with self.assertRaisesRegex(ValueError, "one fault-free"):
            agreement.evaluate(rows + rows[:1])
        with self.assertRaisesRegex(ValueError, "five"):
            agreement.evaluate(rows[:-1])
        rows[0] = assess(replace(rows[0].record, status="provider_error"))
        data = agreement.evaluate(rows)
        self.assertEqual((data["ungraded"], data["rules"], data["high_twice_middle"]), (1, {}, {}))

    def test_two_wrong_votes_can_overrule_the_correct_high_answer(self):
        study.complete(self.spec, solve, grant.resolve, Mock())
        rows = []
        for r in evidence.records(self.spec):
            job = r.trial.case
            if job.workflow.endswith("~middle") and job.variant == 0 and r.trial.worker.effort != "high":
                assert r.capture is not None
                s = r.capture.submissions[0]
                s.state["verdict"] = ["bad"]
                s.effects = [Effect(Write("verdict", "bad"), "stored", True)]
            rows.append(assess(r))
        data = agreement.evaluate(rows)
        table = data["rules"]
        self.assertEqual(data["high_twice_middle"]["passed"], 1)
        for rule in ("majority", "five"):
            self.assertEqual(table[rule]["all"]["wrong_done"], 1)
            self.assertEqual(table[rule]["all"]["pairs_lost"], 1)
            self.assertEqual(table[rule]["all"]["good_high_held"], 0)
        for rule in ("two", "unanimous"):
            self.assertEqual(table[rule]["all"]["wrong_done"], 0)
            self.assertEqual(table[rule]["all"]["good_high_held"], 1)
            self.assertEqual(table[rule]["all"]["passed"], 0)
