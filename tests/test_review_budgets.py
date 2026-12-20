import tempfile
import unittest
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import review_budgets as study
from iraa import review_changes, review_scores, review_study
from iraa.cli import dispatch, parser
from iraa.domain import digest, encode
from iraa.review_items import DEADLINE_MS, proposals
from iraa.transport import Output, ProviderError, Turn
from tests.test_reviews import resolve
from tests.test_trial import ACCEPT, MODEL, OTHER, REJECT


class ReviewBudgetTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "diagnostic"
        self.plan = study.freeze(self.root, (MODEL,), (127,))

    def test_default_proposals_are_distinct_from_the_initial_review_set(self):
        previous = {digest(p.public) for p in proposals((7, 29, 53))}
        fresh = {digest(p.public) for p in proposals(study.SEEDS)}
        self.assertEqual(len(fresh), 168)
        self.assertTrue(previous.isdisjoint(fresh))

    def test_matched_queries_and_unchanged_baseline_protocol(self):
        spec = study.load(self.root)
        self.assertEqual(spec.size, 112)
        self.assertEqual(spec, self.plan)
        groups = defaultdict(list)
        for i in range(spec.size):
            actor, proposal = spec.slot(i)
            groups[proposal.group, proposal.correct].append(proposal.request(actor))
        self.assertEqual(len(groups), 56)
        baseline = review_study.freeze(self.root.parent / "original", (MODEL,), (127,))
        for item in baseline.items:
            left, right = sorted(groups[item.group, item.correct], key=lambda q: q.token_limit)
            self.assertEqual(left, item.request(MODEL))
            self.assertEqual((left.token_limit, right.token_limit), (1024, 4096))
            self.assertEqual(replace(right, token_limit=1024), left)
            self.assertNotEqual(left.signature, right.signature)
        with self.assertRaises(ValueError):
            review_study.load(self.root)

    def test_only_extended_requests_allow_more_output(self):
        for proposal in self.plan.items:
            request = proposal.request(MODEL)
            for n, time, text, expected in [
                (1024, 100, encode(ACCEPT), "finished"),
                (1025, 100, encode(ACCEPT), "finished" if request.token_limit == 4096 else "budget"),
                (4096, DEADLINE_MS, "partial", "malformed" if request.token_limit == 4096 else "budget"),
                (4097, 100, encode(REJECT), "budget"),
                (2048, DEADLINE_MS + 1, encode(ACCEPT), "budget"),
            ]:
                raw = Turn(request.signature, time, Output(text, 100, n, "stop"))
                decision = review_scores.assess(0, MODEL.label, proposal, raw)
                amended = review_changes.assess(decision)
                self.assertEqual(amended.status, expected)
                self.assertEqual(amended.turn, raw)
                if n > 1024:
                    self.assertEqual(decision.status, "budget")
                if expected != "finished":
                    self.assertIsNone(amended.verdict)

    def test_matched_changes_count_recoveries_and_replay_long_answers(self):
        correct = {digest(r.public): r.correct for r in self.plan.items}
        self.assertEqual(len(correct), 56)
        short = {r.request(MODEL).signature: correct[digest(r.public)] for r in self.plan.items}
        calls = Counter()

        def respond(q, _ms):
            calls[q.token_limit] += 1
            approved = short[q.signature]
            if q.token_limit == 1024 and not approved:
                return Output("", 100, 1024, "length")
            return Output(encode(ACCEPT if approved else REJECT), 100, q.token_limit, "stop")

        result = study.complete(self.plan, respond, resolve, Mock())
        self.assertEqual(calls, {1024: 56, 4096: 56})
        self.assertEqual(result["ungraded"], 0)
        data = study.analyze(self.plan)
        low = data["levels"]["1024"]["models"][MODEL.label]["all"]
        high = data["levels"]["4096"]["models"][MODEL.label]["all"]
        self.assertEqual((low["verified"], low["pairs_verified"], low["false_reject"]), (28, 0, 0))
        self.assertEqual((high["verified"], high["pairs_verified"]), (56, 28))
        gains = data["changes"][MODEL.label]
        self.assertEqual(gains["all"]["gains_after_length"], 28)
        self.assertEqual(gains["history"]["pairs_gained"], 14)
        self.assertEqual(gains["evidence"]["pairs_gained"], 14)
        self.assertEqual(gains["all"]["pairs_lost"], 0)
        fresh = study.complete(self.plan, Mock(), Mock(), Mock(), offline=True)
        self.assertEqual(result["decisions_sha256"], fresh["decisions_sha256"])
        path = self.plan.path(1)
        path.write_bytes(self.plan.path(0).read_bytes())
        with self.assertRaisesRegex(ValueError, "invalid review evidence"):
            study.analyze(self.plan)

    def test_good_short_response_lost_at_higher_limit(self):
        correct = {item.request(MODEL).signature: item.correct for item in self.plan.items}

        def respond(q, _ms):
            approve = correct[q.signature] or q.token_limit == 4096
            return Output(encode(ACCEPT if approve else REJECT), 2, 12, "stop")

        study.complete(self.plan, respond, resolve, Mock())
        result = study.analyze(self.plan)
        self.assertEqual(result["levels"]["4096"]["models"][MODEL.label]["all"]["false_accept"], 28)
        counts = result["changes"][MODEL.label]["all"]
        self.assertEqual(
            (counts["pairs_gained"], counts["pairs_lost"], counts["decisions_lost"]), (0, 28, 28)
        )

    def test_partial_coverage_and_bounded_cli(self):
        def invoke(*args):
            return dispatch(parser().parse_args(["review-budgets", str(self.root), *args]))

        with (
            patch("iraa.cli.ollama.resolve", side_effect=resolve),
            patch("iraa.cli.ollama.infer", return_value=Output(encode(ACCEPT), 10, 15, "stop")) as backend,
            patch("iraa.cli._progress"),
        ):
            self.assertEqual(invoke("--resume", "--limit", "3")["remaining"], 109)
            self.assertEqual(invoke("--report")["changes"], {})
            with self.assertRaises(ValueError):
                invoke("--verify")
            self.assertEqual(invoke("--resume")["new_decisions"], 109)
            self.assertEqual(invoke("--verify")["new_decisions"], 0)
            self.assertEqual(backend.call_count, 112)

    def test_outage_is_retained_and_prevents_comparisons(self):
        spec = study.freeze(self.root.parent / "outage", (MODEL, OTHER), (127,))
        with self.assertRaises(ProviderError):
            study.complete(spec, Mock(side_effect=ProviderError("outage")), resolve, Mock())
        new = study.complete(spec, Mock(return_value=Output(encode(REJECT), 1, 8, "stop")), resolve, Mock())
        self.assertEqual(new["ungraded"], 1)
        self.assertEqual(new["new_decisions"], spec.size - 1)
        data = study.analyze(spec)
        self.assertEqual(data["changes"], {})
        self.assertTrue(all(not level["comparisons"] for level in data["levels"].values()))

    def test_invalid_original_or_interrupted_reservation_stops_calls(self):
        infer = Mock()
        self.plan.path(0).write_text("{")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            study.complete(self.plan, infer, resolve, Mock())
        manifest = self.root / "review-budgets.json"
        manifest.write_text(manifest.read_text().replace("4096", "8192", 1))
        with self.assertRaisesRegex(ValueError, "changed"):
            study.complete(self.plan, infer, resolve, Mock())
        infer.assert_not_called()
