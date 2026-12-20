import io
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from iraa import grant, grant_counts
from iraa.count_budget import MAX_GENERATION, CountedBudget
from iraa.domain import digest
from iraa.grant_budget import CONTEXT, Budget
from iraa.protocol import Query
from iraa.transport import Output, Turn


class PriorInputTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.budget = CountedBudget(self.root)
        self.budget.initialize()
        self.control = Query(grant.resolve("gpt-6-luna@high"), "write", "test", {"value": 1}, {}, 7, 1024)
        self.receipts = {}
        self.measure(self.control, 0, 90)
        self.budget.control(self.control, digest(grant_counts._body(self.control)), 90)
        self.reference = replace(self.control, context={"value": 2})
        self.measure(self.reference, 1)
        self.unknown = replace(self.reference, seed=9, token_limit=4096)
        self.hold(self.unknown, 2)
        self.enterContext(patch("iraa.grant_counts._requests", side_effect=lambda _, i: self.receipts[i]))
        self.slots = [(Path("example"), i) for i in (0, 2, 1)]
        self.pairs = self.slots[1:]

    def measure(self, q, index, inputs=420):
        ticket = self.budget.reserve(q.signature, q.actor.effort)
        usage = {"input_tokens": inputs, "output_tokens": 12, "total_tokens": inputs + 12}
        self.budget.settle(ticket, usage, q.token_limit)
        self.receipts[index] = [(q, Turn(q.signature, 1, Output("{}", inputs, 12, "stop")))]

    def hold(self, q, index, status="http_400"):
        ticket = self.budget.reserve(q.signature, q.actor.effort)
        self.budget.hold(ticket, status)
        self.receipts[index] = [(q, Turn(q.signature, 1, None, "provider_error"))]

    def test_offline_match_bounds_a_hold_and_preserves_calls(self):
        before = Budget(self.root).status()
        with (
            patch("pathlib.Path.cwd", return_value=self.root),
            patch("iraa.grant._credential", side_effect=AssertionError),
            patch("iraa.grant_counts._count", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(grant_counts.main(["--link-prior", "example:2", "example:1"]), 0)
            self.assertEqual(grant_counts.main(["--verify", "example:0", "example:1", "example:2"]), 0)
        self.assertEqual(Budget(self.root).status(), before)
        status = self.budget.status()
        self.assertEqual(status["prior_calls"], 1)
        self.assertEqual(status["prior_holds"], 420 + MAX_GENERATION)
        self.assertEqual(status["held"], 90 + 420 + MAX_GENERATION)
        self.assertEqual(status["measured"], before["measured"])
        self.assertEqual(status["full_context_holds"], 0)
        with self.assertRaisesRegex(ValueError, "already registered"):
            grant_counts.link(self.budget, self.pairs)
        for missing in (1, 2):
            with self.assertRaisesRegex(ValueError, "missing original"):
                grant_counts.verify(self.budget, [s for s in self.slots if s[1] != missing])
        self.receipts[1][0] = (
            self.reference,
            Turn(self.reference.signature, 1, Output("{}", 421, 12, "stop")),
        )
        with self.assertRaisesRegex(ValueError, "missing original"):
            grant_counts.verify(self.budget, self.slots)

    def test_different_request_or_effort_cannot_borrow_usage(self):
        for change in (
            {"system": "slightly different"},
            {"schema": {"type": "object"}},
            {"context": {"value": "2"}},
            {"stage": "report"},
            {"actor": grant.resolve("gpt-6-luna@xhigh")},
        ):
            q = replace(self.reference, **change)
            self.receipts[1] = [(q, Turn(q.signature, 1, Output("{}", 420, 12, "stop")))]
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "identical counting input"):
                grant_counts.link(self.budget, self.pairs)
        self.assertEqual(self.budget.status()["full_context_holds"], CONTEXT)

    def test_no_duplicate_future_or_partial_registration(self):
        with self.assertRaises(ValueError):
            grant_counts.link(self.budget, self.pairs[:1])
        with self.assertRaisesRegex(ValueError, "twice"):
            grant_counts.link(self.budget, self.pairs * 2)
        future = replace(self.reference, seed=11)
        self.hold(replace(future, seed=10), 3, "envelope")
        self.measure(future, 4)
        with self.assertRaisesRegex(ValueError, "missing prior"):
            grant_counts.link(self.budget, self.pairs + [(Path("example"), i) for i in (3, 4)])
        self.assertEqual(self.budget.prior(), [])
        self.assertEqual(self.budget.status()["full_context_holds"], 2 * CONTEXT)
        grant_counts.link(self.budget, [(Path("example"), i) for i in (3, 1)])
        self.assertEqual(self.budget.status()["prior_calls"], 1)
        self.assertEqual(self.budget.status()["full_context_holds"], CONTEXT)

    def test_in_flight_or_ambiguous_reservations_remain_in_full(self):
        ticket = self.budget.reserve(self.unknown.signature, self.unknown.actor.effort)
        with self.assertRaisesRegex(ValueError, "idle generation"):
            grant_counts.link(self.budget, self.pairs)
        self.budget.hold(ticket, "envelope")
        with self.assertRaisesRegex(ValueError, "unique closed hold"):
            grant_counts.link(self.budget, self.pairs)
        self.assertEqual(self.budget.status()["full_context_holds"], 2 * CONTEXT)

    def test_conflicting_measurements_and_tampering_stop_collection(self):
        grant_counts.link(self.budget, self.pairs)
        self.measure(self.reference, 3, 421)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.budget.check_room()
        with self.budget._transaction() as db:
            db.execute("UPDATE prior_inputs SET inputs=10")
        with self.assertRaisesRegex(ValueError, "changed prior"):
            self.budget.check_room()
