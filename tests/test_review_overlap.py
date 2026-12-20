import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import grant, handoff_study, review_overlap
from iraa.dockets import study
from iraa.domain import encode
from iraa.transport import Output, ProviderError
from tests.test_dockets import ACTOR, solve


def response(verdict):
    return Output(encode({"verdict": verdict, "advice": "check"}), 100, 38, "stop")


class OverlapTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.hosted = self.root / "hosted"
        self.local = self.root / "local"
        self.other = replace(ACTOR, name="other:1", backend="ollama/test")

    def prepare(self, worker=solve):
        original = study.freeze(self.root / "journal", (ACTOR,), (1123,), 12, ("review",))
        study.complete(original, worker, grant.resolve, Mock())
        first = handoff_study.freeze(self.hosted, "journal", ACTOR)
        second = handoff_study.freeze(self.local, "journal", ACTOR, local=self.other)
        handoff_study.complete(first, Mock(return_value=response("accept")), grant.resolve, Mock())
        return second

    def test_counts_jobs_and_distinct_proposals_separately(self):
        plan = self.prepare()
        judge = Mock(side_effect=[response("accept"), response("reject")])
        handoff_study.complete(plan, judge, lambda _: self.other, Mock())
        result = review_overlap.compare(self.hosted, self.local)
        self.assertEqual((result["assigned"], result["submitted"], result["distinct"]), (6, 6, 2))
        self.assertEqual(
            result["acceptances"]["jobs"]["correct"],
            {"both": 3, "hosted_only": 3, "local_only": 0, "neither": 0},
        )
        self.assertEqual(result["acceptances"]["proposals"]["correct"]["hosted_only"], 1)
        with self.assertRaisesRegex(ValueError, "hosted review first"):
            review_overlap.compare(self.local, self.hosted)
        with (self.local / "results.json").open("a") as out:
            out.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            review_overlap.compare(self.hosted, self.local)

    def test_abstention_holds_wrong_change_and_failed_turn_suppresses_overlap(self):
        def wrong(req, ms):
            if req.stage == "write":
                return Output(encode({"writes": []}), 10, 10, "stop")
            return solve(req, ms)

        plan = self.prepare(wrong)
        handoff_study.complete(plan, Mock(return_value=response("abstain")), lambda _: self.other, Mock())
        self.assertEqual(
            review_overlap.compare(self.hosted, self.local)["acceptances"]["jobs"]["wrong"]["hosted_only"], 6
        )
        new = self.root / "failed"
        partial = handoff_study.freeze(new, "journal", ACTOR, local=self.other)
        with self.assertRaises(ProviderError):
            handoff_study.complete(
                partial, Mock(side_effect=ProviderError("test")), lambda _: self.other, Mock()
            )
        handoff_study.complete(partial, Mock(return_value=response("accept")), lambda _: self.other, Mock())
        data = review_overlap.compare(self.hosted, new)
        self.assertEqual(data["gaps"]["local"], 1)
        self.assertIsNone(data["acceptances"])
        self.assertNotIn("matched", data)

    def test_unrelated_source_has_no_comparison(self):
        self.prepare()
        journal = study.freeze(self.root / "another", (ACTOR,), (1117,), 12, ("review",))
        study.complete(journal, solve, grant.resolve, Mock())
        local = handoff_study.freeze(self.root / "other", "another", ACTOR, local=self.other)
        handoff_study.complete(local, Mock(return_value=response("accept")), lambda _: self.other, Mock())
        with self.assertRaisesRegex(ValueError, "same journal"):
            review_overlap.compare(self.hosted, local.root)
