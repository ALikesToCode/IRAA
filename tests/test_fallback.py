import json
import tempfile
import unittest
from contextlib import chdir
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import collection, counted_study, fallback, fallback_study, grant, grant_record, review_study
from iraa.count_budget import CountedBudget
from iraa.domain import digest, encode
from iraa.transport import Output
from tests.test_grant import response


def verdict(ok):
    return Output(encode({"verdict": "accept" if ok else "reject", "advice": ""}), 230, 45, "stop")


class FallbackTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.spec = fallback_study.freeze(self.root / "runs" / "sample")

    def test_only_the_instruction_changes_in_each_comparison(self):
        self.assertEqual(self.spec.size, 80)
        (actor,) = self.spec.reviewers
        pairs = {}
        for item in self.spec.items:
            q = item.request(actor)
            pairs.setdefault(digest(q.context), {})[item.condition] = q
            seats = q.context["seats"]
            routine = next(s for s in seats if s[3] == 9)
            other = next(s for s in seats if s[3] == 90)
            self.assertEqual(
                item.correct, q.context["proposal"] == (routine if routine[2] == "available" else other)[0]
            )
            self.assertFalse(set("ABK").intersection(s[0] for s in seats))
        self.assertEqual(len(pairs), 40)
        for pair in pairs.values():
            a, b = pair["original"], pair["explicit"]
            self.assertIn(fallback.ORIGINAL, a.system)
            self.assertEqual(replace(a, system=a.system.replace(fallback.ORIGINAL, fallback.EXPLICIT)), b)

    def test_reference_with_one_lost_and_two_gained_groups_and_replay(self):
        def replies(q, remaining):
            (actor,) = self.spec.reviewers
            item = next(i for i in self.spec.items if i.request(actor) == q)
            fail = item.seed in ((2101, 2102) if item.condition == "original" else (2103,))
            return verdict(item.correct != (fail and item.family == "fallback" and not item.correct))

        fallback_study.complete(self.spec, replies, grant.resolve, Mock())
        report = json.loads((self.spec.root / "results.json").read_bytes())["comparison"]
        self.assertEqual(report["gained"], [2101, 2102])
        self.assertEqual(report["lost"], [2103])
        self.assertEqual(report["conditions"]["original"]["by_proposed_tier"]["fallback"]["false_accept"], 2)
        self.assertEqual(report["conditions"]["explicit"]["all"]["pairs_verified"], 19)
        self.assertEqual(
            collection.snapshot(self.root / "runs", ["sample"], [])["studies"]["counts"]["graded"], 80
        )
        with self.assertRaisesRegex(ValueError, "closed"):
            fallback_study.complete(self.spec, Mock(), grant.resolve, Mock())
        out = self.spec.root / "results.json"
        out.write_bytes(out.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "export"):
            fallback_study.complete(self.spec, Mock(), Mock(), Mock(), offline=True)

    def test_early_cutoff_withholds_the_suffix_and_suppresses_the_result(self):
        infer = Mock(return_value=Output("{", 16744, 256, "length"))
        got = fallback_study.complete(self.spec, infer, grant.resolve, Mock())
        self.assertEqual(got["coverage"], {"malformed": 2, "withheld": 78})
        self.assertEqual(infer.call_count, 2)
        self.assertIsNone(json.loads((self.spec.root / "results.json").read_bytes())["comparison"])
        review_study._record(self.spec, 2, infer)
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            list(fallback_study.records(self.spec))

    def test_no_response_has_one_hold_and_no_unattempted_calls(self):
        self.enterContext(chdir(self.root))
        CountedBudget(self.root).initialize()
        self.enterContext(patch.object(grant, "_credential", return_value=b"local-test-only"))
        post = self.enterContext(patch.object(grant, "_send", side_effect=[response(), TimeoutError()]))
        with (
            patch.object(
                counted_study.FullReservationBudget, "status", return_value={"remaining": 1_085_227}
            ),
            self.assertRaisesRegex(ValueError, "insufficient allowance"),
        ):
            counted_study.collect(self.spec.root, None)
        post.assert_not_called()
        got = counted_study.collect(self.spec.root, None)
        self.assertEqual(got["coverage"], {"malformed": 1, "budget": 1, "withheld": 78})
        ledger = grant_record.snapshot(self.root, ["sample"], [])["accounting"]
        self.assertEqual((ledger["matched_calls"], ledger["matched_without_usage"]), (1, 1))
        self.assertEqual(post.call_count, 2)

    def test_no_verification_of_unstarted_or_altered_evidence(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            fallback_study.complete(self.spec, Mock(), Mock(), Mock(), offline=True)
        path = self.spec.root / fallback_study.FILE
        data = json.loads(path.read_bytes())
        data["manifest"]["per_call"] += 1
        path.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "changed fallback"):
            fallback_study.load(self.spec.root)
