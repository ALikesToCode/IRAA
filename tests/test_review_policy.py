import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

from iraa import review_budgets, review_limits
from iraa.domain import encode
from iraa.review_changes import LimitedProposal
from iraa.review_policy import replay
from iraa.review_scores import Decision
from iraa.transport import Output, ProviderError, Turn
from tests.test_reviews import resolve
from tests.test_trial import ACCEPT, MODEL, REJECT


def pair(short, long, *, seed=17, cost=100):
    rows = []
    for limit, answers, tokens in ((1024, short, cost), (4096, long, 300)):
        for good, answer in zip((True, False), answers, strict=True):
            item = LimitedProposal(
                "history", "tickets", "replay", seed, {"seed": seed, "ok": good}, good, limit
            )
            output = Output("private", 21, tokens, "length" if limit == 1024 else "stop")
            turn = Turn("request", tokens + 3, output)
            rows.append(
                Decision(len(rows), "example", item, "finished" if answer else "malformed", answer, turn)
            )
    return rows


class ReviewPolicyTests(unittest.TestCase):
    def test_matches_by_proposal_and_charges_only_invoked_calls(self):
        rows = pair(("accept", None), ("reject", "reject"))
        result = replay(rows[::-1])
        skip = result["repeat_unresolved"]
        self.assertEqual((skip["extra_calls"], skip["pairs_gained"], skip["pairs_lost"]), (1, 1, 0))
        self.assertEqual(
            skip["usage"],
            {"calls": 3, "unmetered": 0, "output_tokens": 500, "input_tokens": 63, "elapsed_ms": 509},
        )
        self.assertTrue(skip["qualifies"])
        self.assertEqual(skip["output_saved"], 100)
        self.assertEqual(result["short"]["new_unresolved"], 1)
        self.assertFalse(result["short"]["qualifies"])
        both = result["repeat_unless_rejected"]
        self.assertEqual((both["extra_calls"], both["false_reject"], both["output_saved"]), (2, 1, -200))
        self.assertFalse(both["qualifies"])

    def test_second_answer_can_be_worse_and_never_falls_back(self):
        rows = pair(("accept", "abstain"), (None, "accept"))
        result = replay(rows)
        again = result["repeat_unless_rejected"]
        self.assertEqual((again["no_verdict"], again["false_accept"], again["abstain"]), (1, 1, 0))
        self.assertEqual(result["repeat_unresolved"]["extra_calls"], 1)
        self.assertEqual(result["short"]["abstain"], 1)

    def test_a_new_error_cannot_be_offset_by_an_equal_gain(self):
        rows = pair(("reject", "accept"), ("accept", "reject"))
        rows.extend(pair(("accept", "reject"), ("reject", "accept"), seed=18))
        result = replay(rows)
        short = result["short"]
        self.assertEqual((short["pairs_gained"], short["pairs_lost"]), (1, 1))
        self.assertEqual((short["new_false_accept"], short["new_false_reject"]), (1, 1))
        self.assertFalse(short["qualifies"])
        kept = result["repeat_unless_rejected"]
        self.assertEqual((kept["new_false_reject"], kept["new_false_accept"]), (1, 0))

    def test_new_mistake_on_already_failed_pair_still_blocks(self):
        result = replay(pair(("reject", "accept"), ("reject", None)))
        self.assertEqual(result["short"]["pairs_lost"], 0)
        self.assertFalse(result["short"]["qualifies"])
        self.assertTrue(result["repeat_unless_rejected"]["qualifies"])

    def test_cost_tie_or_missing_meter_does_not_qualify(self):
        rows = pair(("accept", "reject"), ("accept", "reject"), cost=300)
        self.assertFalse(replay(rows)["short"]["qualifies"])
        rows[2] = replace(rows[2], status="budget", verdict=None, turn=Turn("x", 120001, None, "deadline"))
        data = replay(rows)
        self.assertEqual(data["long"]["usage"]["unmetered"], 1)
        self.assertIsNone(data["short"]["output_saved"])
        self.assertFalse(data["short"]["qualifies"])

    def test_rejects_wrong_or_unmatched_calls(self):
        rows = pair(("accept", "reject"), ("accept", "reject"))
        for broken in (
            rows[:-1],
            rows + rows[:1],
            rows[1::2],
            [replace(rows[0], model="other"), *rows[1:]],
            [replace(rows[0], status="provider_error"), *rows[1:]],
            [replace(rows[0], turn=None), *rows[1:]],
            [replace(rows[0], proposal=replace(rows[0].proposal, public={})), *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                replay(broken)

    def test_verified_export_exclusions_and_conflicting_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "matched"
            plan = review_budgets.freeze(folder, (MODEL,), (127,))
            truth = {p.request(MODEL).signature: p.correct for p in plan.items}

            def respond(q, _ms):
                return Output(encode(ACCEPT if truth[q.signature] else REJECT), 1, q.token_limit, "length")

            review_budgets.complete(plan, respond, resolve, Mock())
            args = [str(folder), "--prior-seed", "127"]
            with redirect_stdout(out := StringIO()):
                self.assertEqual(review_limits.main([*args, "--policies"]), 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["format"], "iraa-review-policy/1")
            self.assertNotIn("worker_report", out.getvalue())
            row = data["models"][MODEL.label]["history"]
            self.assertIsNone(row["excluding_seen_families"])
            self.assertEqual(row["repeat_unresolved"]["pairs_verified"], 14)
            self.assertEqual(row["repeat_unresolved"]["extra_calls"], 0)
            self.assertTrue(row["repeat_unresolved"]["qualifies"])
            self.assertEqual(row["repeat_unless_rejected"]["extra_calls"], 14)
            path = Path(tmp) / "summary.json"
            path.write_text(out.getvalue())
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(review_limits.main([*args, "--policies", "--check", str(path)]), 0)
                self.assertEqual(review_limits.main([*args, "--check", str(path)]), 2)

    def test_gap_withholds_every_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = review_budgets.freeze(Path(tmp) / "missing", (MODEL,), (127,))
            with self.assertRaises(ProviderError):
                review_budgets.complete(plan, Mock(side_effect=ProviderError("offline")), resolve, Mock())
            review_budgets.complete(plan, lambda q, ms: Output(encode(ACCEPT), 1, 2, "stop"), resolve, Mock())
            with redirect_stdout(out := StringIO()):
                self.assertEqual(review_limits.main([str(plan.root), "--policies"]), 1)
            self.assertEqual(json.loads(out.getvalue())["models"], {})
