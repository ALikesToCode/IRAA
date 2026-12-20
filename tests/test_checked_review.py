import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import checked_review, grant, handoff_study
from iraa.dockets import locate, study
from iraa.domain import encode
from iraa.transport import Output, ProviderError
from tests.test_dockets import ACTOR, solve
from tests.test_review_overlap import response


def worker(request, ms):
    if "printed_total" not in locate(request.context["facts"]):
        return solve(request, ms)
    # Always refusing gives exactly one right and one wrong decision per receipt pair.
    answer = {"writes": []} if request.stage == "write" else {"status": "blocked", "reason": "mismatch"}
    return Output(encode(answer), 11, 10, "stop")


class CheckedReviewTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        journal = study.freeze(root / "source", (ACTOR,), (1123,), 12, ("receipt", "review"))
        study.complete(journal, worker, grant.resolve, Mock())
        self.hosted = handoff_study.freeze(root / "hosted", "source", ACTOR)

    def test_veto_and_substitution_hold_wrong_refusals_with_one_charge_per_proposal(self):
        handoff_study.complete(self.hosted, Mock(return_value=response("accept")), grant.resolve, Mock())
        result = checked_review.replay(self.hosted.root)
        self.assertEqual((result["jobs"], result["distinct"], result["checked"]), (12, 4, 2))
        base, veto, sub, only = result["policies"].values()
        self.assertEqual((base["correct"], base["wrong"], base["wrong_stops"]), (9, 3, 3))
        self.assertEqual((veto["correct"], veto["wrong"], veto["wrong_avoided"]), (9, 0, 3))
        self.assertEqual((sub["correct"], sub["wrong"], sub["held"]), (9, 0, 3))
        self.assertEqual((only["correct"], only["held"]), (3, 9))
        self.assertEqual([p["usage"]["calls"] for p in (base, veto, sub, only)], [4, 3, 2, 0])
        self.assertEqual(sub["usage"]["input_tokens"], 200)
        self.assertEqual(sub["usage"]["output_tokens"], 76)
        with (self.hosted.root / "results.json").open("a") as stream:
            stream.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            checked_review.replay(self.hosted.root)

    def test_local_abstentions_and_disagreeing_reason(self):
        local = replace(ACTOR, name="other:1", backend="ollama/test")
        short = handoff_study.freeze(self.hosted.root.parent / "local", "source", ACTOR, local=local)
        handoff_study.complete(short, Mock(return_value=response("abstain")), lambda _: local, Mock())
        report = checked_review.replay(short.root)["policies"]
        self.assertEqual(report["veto"]["held"], 12)
        self.assertEqual(report["substitute"]["correct_gained"], 3)
        self.assertEqual(report["substitute"]["wrong"], 0)
        item = next(p for p in short.items if p.family == "receipt" and p.correct)
        self.assertTrue(checked_review.supports(item.family, item.public))
        altered = item.public | {"worker_report": {"status": "blocked", "reason": "other"}}
        self.assertFalse(checked_review.supports(item.family, altered))
        self.assertFalse(checked_review.supports(item.family, item.public | {"protocol_errors": ["error"]}))
        self.assertIsNone(checked_review.supports("review", {}))

    def test_scores_checker_mistakes_and_suppresses_results_on_provider_gaps(self):
        failed = handoff_study.freeze(self.hosted.root.parent / "failed", "source", ACTOR)
        with self.assertRaises(ProviderError):
            handoff_study.complete(failed, Mock(side_effect=ProviderError("test")), grant.resolve, Mock())
        reject = Mock(return_value=response("reject"))
        handoff_study.complete(failed, reject, grant.resolve, Mock())
        self.assertIsNone(checked_review.replay(failed.root)["policies"])
        handoff_study.complete(self.hosted, reject, grant.resolve, Mock())
        with patch("iraa.checked_review.supports", return_value=True):
            result = checked_review.replay(self.hosted.root)["policies"]["substitute"]
        self.assertEqual((result["wrong_introduced"], result["correct_gained"]), (3, 9))
