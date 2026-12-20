import json
import tempfile
import unittest
from contextlib import chdir
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import (
    collection,
    counted_study,
    grant,
    grant_record,
    review_study,
    seat_reviews,
    seat_study,
)
from iraa.count_budget import CountedBudget
from iraa.domain import digest, encode
from iraa.transport import Output, ProviderError, Turn
from tests.test_grant import response


def answer(accept):
    return Output(encode({"verdict": "accept" if accept else "reject", "advice": ""}), 180, 20, "stop")


class SeatTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "runs" / "seat"
        self.spec = seat_study.freeze(self.folder)

    def collect(self, infer):
        return seat_study.complete(self.spec, infer, grant.resolve, Mock())

    def test_crossed_answers_hide_labels_and_rotate_reviewers(self):
        self.assertEqual(self.spec.size, 160)
        for pos, item in enumerate(self.spec.items):
            batch = [self.spec.slot(pos * 5 + i) for i in range(5)]
            self.assertEqual(batch[0][0], self.spec.reviewers[pos % 5])
            self.assertEqual({a for a, _ in batch}, set(self.spec.reviewers))
            for actor, entry in batch:
                self.assertEqual(item, entry)
                request = item.request(actor)
                self.assertEqual(request.token_limit, 256)
                self.assertEqual(set(request.context), {"work", "columns", "seats", "proposal"})
        for pair in seat_reviews.contrasts():
            rows = [item for item in self.spec.items if item.family == pair[0].name]
            self.assertEqual(len(rows), 4)
            for sample in pair:
                facts = seat_reviews.public(sample)
                seen = [r for r in rows if facts.items() <= r.public.items()]
                self.assertCountEqual([r.correct for r in seen], [True, False])
                self.assertEqual([r.condition for r in seen if r.correct], [sample.expected or "hold"])

    def test_no_one_sided_policy_clears_a_boundary(self):
        rules = [
            lambda x: True,
            lambda x: False,
            lambda x: x["proposal"] == "B",
            lambda x: int(digest(x["seats"])[0], 16) > 8,
        ]
        for rule in rules:
            decisions = []
            for index, item in enumerate(self.spec.items):
                turn = review_study.assess(
                    index, "control", item, Turn("0" * 64, 1, answer(rule(item.public)))
                )
                decisions.append(turn)
            self.assertEqual(seat_study._scores(decisions)["complete_boundaries"], 0)

    def test_reference_replay_and_export_integrity(self):
        labels = {
            digest(item.request(self.spec.reviewers[0]).context): item.correct for item in self.spec.items
        }
        self.assertEqual(len(labels), 32)
        self.collect(lambda q, ms: answer(labels[digest(q.context)]))
        results = seat_study.analyze(self.spec)
        for model in results["models"].values():
            self.assertEqual((model["complete_boundaries"], model["pairs_verified"]), (8, 16))
        self.assertEqual(
            collection.snapshot(self.root / "runs", ["seat"], [])["studies"]["counts"]["graded"], 160
        )
        with self.assertRaisesRegex(ValueError, "closed"):
            self.collect(Mock())
        out = self.folder / "results.json"
        out.write_bytes(out.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "export"):
            seat_study.complete(self.spec, Mock(), Mock(), Mock(), offline=True)

    def test_budget_cutoff_and_malformed_answer_cannot_be_approvals(self):
        infer = Mock(return_value=Output("{", 40744, 256, "length"))
        receipt = self.collect(infer)
        self.assertEqual(receipt["coverage"], {"malformed": 2, "withheld": 158})
        self.assertEqual(infer.call_count, 2)
        self.assertEqual(seat_study.analyze(self.spec)["models"], {})
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            review_study._record(self.spec, 3, infer)
            list(seat_study.records(self.spec))

    def test_unanswered_call_ends_collection_and_survives_replay(self):
        for exc, status in [(TimeoutError(), "budget"), (ProviderError(), "provider_error")]:
            with self.subTest(status):
                self.spec = seat_study.freeze(self.root / status)
                infer = Mock(side_effect=exc)
                receipt = self.collect(infer)
                self.assertEqual(receipt["coverage"], {status: 1, "withheld": 159})
                self.assertEqual(infer.call_count, 1)
                self.assertEqual(
                    seat_study.complete(self.spec, Mock(), Mock(), Mock(), offline=True), receipt
                )

    def test_review_receipts_and_held_suffix_reconcile_with_grant(self):
        self.enterContext(chdir(self.root))
        ledger = CountedBudget(self.root)
        ledger.initialize()
        self.enterContext(patch.object(grant, "_credential", return_value=b"local-test-only"))
        post = self.enterContext(patch.object(grant, "_send", side_effect=[response(), TimeoutError()]))
        with (
            patch.object(
                counted_study.FullReservationBudget, "status", return_value={"remaining": 1_133_729}
            ),
            self.assertRaisesRegex(ValueError, "insufficient allowance"),
        ):
            counted_study.collect(self.folder, None)
        post.assert_not_called()
        receipt = counted_study.collect(self.folder, None)
        self.assertEqual(receipt["attempted"], 2)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(receipt["coverage"], {"malformed": 1, "budget": 1, "withheld": 158})
        report = grant_record.snapshot(self.root, ["seat"], [])
        self.assertEqual(report["accounting"]["matched_calls"], 1)
        self.assertEqual(report["accounting"]["matched_without_usage"], 1)

    def test_manifest_and_order_checked_before_inference(self):
        infer = Mock(return_value=answer(True))
        review_study._record(self.spec, 1, infer)
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            self.collect(infer)
        self.assertEqual(infer.call_count, 1)
        marker = self.folder / seat_study.FILE
        data = json.loads(marker.read_bytes())
        data["manifest"]["planned"] = 1
        marker.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "plan"):
            seat_study.load(self.folder)

    def test_changed_contrast_cannot_silently_expand(self):
        a, b = seat_reviews.contrasts()[0]
        with (
            patch.object(seat_reviews, "contrasts", return_value=[(a, replace(b, work="hard"))]),
            self.assertRaisesRegex(ValueError, "one changed cell"),
        ):
            seat_reviews.proposals()
