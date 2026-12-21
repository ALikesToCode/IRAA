import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

from iraa import review_budgets, review_limits, review_study
from iraa.domain import digest, encode
from iraa.transport import Output, ProviderError
from tests.test_reviews import resolve
from tests.test_trial import ACCEPT, MODEL, OTHER, REJECT


class ReviewLimitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "limits"
        self.plan = review_budgets.freeze(self.root, (MODEL,), (127,))
        self.truth = {p.request(MODEL).signature: p.correct for p in self.plan.items}

    def complete(self, responder):
        review_budgets.complete(self.plan, responder, resolve, Mock())

    def test_length_stops_can_become_mistaken_approvals(self):
        def respond(q, _ms):
            if q.token_limit == 1024:
                return Output("partial private reply", 5, 1024, "length")
            return Output(encode(ACCEPT), 5, 1200, "stop")

        self.complete(respond)
        data = review_limits.compare(self.root)
        self.assertNotIn("partial private reply", encode(data))
        self.assertNotIn("worker_report", encode(data))
        row = data["models"][MODEL.label]["all"]
        self.assertEqual(row["changes"]["gains_after_length"], 28)
        self.assertEqual(row["changes"]["pairs_gained"], 0)
        self.assertEqual(row["limits"]["1024"]["no_verdict_incorrect"], 28)
        self.assertEqual(row["limits"]["4096"]["false_accept"], 28)
        self.assertEqual(row["limits"]["4096"]["usage"]["output_tokens"], 56 * 1200)
        self.assertEqual(
            row["transitions"],
            [
                {
                    "proposal": kind,
                    "before": "malformed",
                    "after": action,
                    "short_length_stop": True,
                    "count": 28,
                }
                for kind, action in (("flawed", "false_accept"), ("good", "correct"))
            ],
        )

    def test_valid_length_stops_are_distinct_from_malformed_and_abstaining(self):
        def respond(q, _ms):
            if q.token_limit == 1024:
                return Output(encode(ACCEPT if self.truth[q.signature] else REJECT), 1, 1024, "length")
            if self.truth[q.signature]:
                return Output(encode(REJECT), 1, 5, "stop")
            return Output(encode({"verdict": "abstain", "advice": ""}), 1, 8, "stop")

        self.complete(respond)
        result = review_limits.compare(self.root, (7, 29, 53))
        row = result["models"][MODEL.label]["history"]
        self.assertEqual(row["limits"]["1024"]["pairs_verified"], 14)
        self.assertEqual(row["changes"]["pairs_lost"], 14)
        self.assertEqual(row["limits"]["4096"]["abstain_incorrect"], 14)
        self.assertEqual(row["limits"]["4096"]["false_reject"], 14)
        self.assertTrue(all(t["before"] == "correct" for t in row["transitions"]))
        self.assertNotIn("excluding_seen_families", row)

    def test_content_overlap_drops_whole_families_only_from_the_sensitivity_check(self):
        plan = review_budgets.freeze(self.root.parent / "later", (MODEL,), (6901, 6911))
        prior = (7, 29, 53, 127, 130, 132, 613, 6001, 6011, 6029, 6301, 6311, 6329, 6601, 6611, 6629, 8219)
        review_budgets.complete(plan, lambda q, ms: Output(encode(REJECT), 1, 2, "stop"), resolve, Mock())
        data = review_limits.compare(plan.root, prior)
        self.assertEqual(
            data["inputs"]["evidence"]["seen_in_prior"], {"hindi": 2, "errands": 4, "fleet-route": 4}
        )
        self.assertEqual(data["inputs"]["history"]["seen_in_prior"], {})
        row = data["models"][MODEL.label]["evidence"]
        self.assertEqual(row["limits"]["4096"]["pairs"], 28)
        self.assertEqual(row["excluding_seen_families"]["limits"]["4096"]["pairs"], 22)
        all_seen = review_limits.compare(plan.root, (6901, 6911))
        self.assertIsNone(all_seen["models"][MODEL.label]["history"]["excluding_seen_families"])

    def test_over_budget_answers_get_no_credit(self):
        self.complete(lambda q, ms: Output(encode(ACCEPT), 1, q.token_limit + 1, "stop"))
        info = review_limits.compare(self.root)["models"][MODEL.label]["history"]
        self.assertEqual(info["limits"]["4096"]["status"], {"budget": 28})
        self.assertTrue(all(t["after"] == "budget" for t in info["transitions"]))

    def test_partial_or_outage_cannot_rank_any_model(self):
        with self.assertRaises(ValueError):
            review_limits.compare(self.root)
        spec = review_budgets.freeze(self.root.parent / "outage", (MODEL, OTHER), (127,))
        with self.assertRaises(ProviderError):
            review_budgets.complete(spec, Mock(side_effect=ProviderError("offline")), resolve, Mock())
        review_budgets.complete(spec, lambda q, ms: Output(encode(ACCEPT), 2, 8, "stop"), resolve, Mock())
        with redirect_stdout(out := StringIO()):
            self.assertEqual(review_limits.main([str(spec.root)]), 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data["study"]["ungraded"], 1)
        self.assertEqual(data["models"], {})

    def test_offline_export_and_changed_evidence(self):
        self.complete(lambda q, ms: Output(encode(REJECT), 1, 4, "stop"))
        args = [str(self.root), "--prior-seed", "7"]
        path = self.root.parent / "aggregate.json"
        with redirect_stdout(out := StringIO()):
            self.assertEqual(review_limits.main(args), 0)
        path.write_text(out.getvalue())
        with redirect_stdout(check := StringIO()):
            self.assertEqual(review_limits.main([*args, "--check", str(path)]), 0)
        self.assertEqual(json.loads(check.getvalue())["sha256"], digest(json.loads(out.getvalue())))
        with redirect_stderr(StringIO()):
            self.assertEqual(review_limits.main([str(self.root), "--check", str(path)]), 2)
        with redirect_stderr(StringIO()):
            path.write_text('{"forged":true}')
            self.assertEqual(review_limits.main([*args, "--check", str(path)]), 2)
        (self.root / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed output"):
            review_limits.compare(self.root)

    def test_wrong_study_kind_is_rejected(self):
        other = review_study.freeze(self.root.parent / "standard", (MODEL,), (127,))
        with self.assertRaisesRegex(ValueError, "matched review"):
            review_limits.compare(other.root)
