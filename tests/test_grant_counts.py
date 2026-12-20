import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import counted_study, grant, grant_audit, grant_counts
from iraa.count_budget import MAX_GENERATION, CountedBudget, FullReservationBudget
from iraa.dockets import study
from iraa.domain import digest, encode
from iraa.grant_budget import CAP, CONTEXT, Budget
from iraa.transport import ProviderError
from tests.test_dockets import ACTOR
from tests.test_grant import response


class CountTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.cwd", return_value=self.root))
        self.enterContext(patch("iraa.grant._credential", return_value=b"unused-private-control"))
        self.plan = study.freeze(self.root / "journal", (ACTOR,), (5,), 12, ("review",))
        self.budget = CountedBudget(self.root)
        self.budget.initialize()
        with patch("iraa.grant._send", return_value=response()):
            study.complete(self.plan, grant.infer, grant.resolve, Mock(), limit=1)
        self.control = grant_counts._requests(self.plan.root, 0)[0][0]
        self.receipt = self.root / "calibration.jsonl"
        self.header = {
            "signature": self.control.signature,
            "expected": 130,
            "count_request": digest(grant_counts._body(self.control)),
        }
        self.receipt.write_text(encode(self.header) + "\n" + encode({"status": 200, "inputs": 130}) + "\n")

    def initialize(self):
        grant_counts.register(self.budget, self.receipt, self.plan.root, 0)

    def failure(self, err):
        with patch("iraa.grant._send", side_effect=err):
            try:
                study.complete(self.plan, grant.infer, grant.resolve, Mock(), limit=1)
            except ProviderError:
                pass
        return grant_counts._requests(self.plan.root, 1)[0][0]

    def test_full_reservations_refuse_switching_after_calibration(self):
        baseline = FullReservationBudget(self.root)
        self.assertEqual(baseline.status(), self.budget.status())
        baseline.check_room()
        self.initialize()
        before = self.budget.status()
        with self.assertRaisesRegex(ValueError, "supply --proof"):
            baseline.reserve("unopened", "high")
        with patch("iraa.grant._send") as send, self.assertRaisesRegex(ValueError, "supply --proof"):
            counted_study.collect(self.plan.root, None)
        send.assert_not_called()
        self.assertEqual(before, self.budget.status())
        with self.assertRaisesRegex(ValueError, "missing inputs"):
            counted_study.collect(self.plan.root, [])

    def test_measured_control_and_exact_receipts_leave_original_log_unchanged(self):
        self.initialize()
        q = self.failure(TimeoutError())
        before = Budget(self.root).status()
        with patch("iraa.grant_counts._count", return_value=900) as count:
            grant_counts.measure(self.budget, self.plan.root, 1)
        body = grant.payload(q)
        del body["max_output_tokens"], body["store"]
        self.assertEqual(count.call_args.args[0], body)
        self.assertEqual(Budget(self.root).status(), before)
        result = self.budget.status()
        self.assertEqual(result["calls"], {"measured": 2, "deadline": 1})
        self.assertEqual(result["measured"], 360)
        self.assertEqual(result["counting_holds"], 1030)
        self.assertEqual(result["bounded_holds"], MAX_GENERATION + 900)
        self.assertEqual(result["remaining"], CAP - 360 - 1030 - 900 - MAX_GENERATION)
        slots = [(self.plan.root, 0), (self.plan.root, 1)]
        grant_counts.verify(self.budget, slots)
        with self.assertRaisesRegex(ValueError, "missing inputs"):
            grant_counts.verify(self.budget, slots[:1])
        with patch("iraa.grant_counts._count", side_effect=AssertionError), self.assertRaises(ValueError):
            grant_counts.measure(self.budget, self.plan.root, 1)
        with patch("iraa.grant._send", return_value=response()) as generate:
            result = counted_study.collect(self.plan.root, slots)
        self.assertEqual(generate.call_count, 20)
        self.assertEqual(result["new_trials"], 10)
        audit = grant_audit.reconcile(self.budget, [self.plan.root])
        self.assertFalse(audit["balanced"])
        self.assertEqual(audit["matched_without_usage"], 1)
        self.assertEqual(audit["matched_calls"], 22)
        self.assertEqual(audit["maximum_accounted_tokens"], 22 * 180 + 1030 + MAX_GENERATION + 900)

    def test_tampered_control_or_changed_bound_cannot_authorize_collection(self):
        other = self.root / "bad"
        other.write_text(encode(self.header) + "\n" + encode({"status": 200, "inputs": 129}) + "\n")
        with self.assertRaises(ValueError):
            grant_counts.register(self.budget, other, self.plan.root, 0)
        self.assertFalse(self.budget.proofs())
        self.initialize()
        with self.assertRaises(ValueError):
            self.initialize()
        with self.budget._transaction() as db:
            db.execute("UPDATE input_counts SET inputs=129")
        with self.assertRaises(ValueError):
            self.budget.check_room()

    def test_live_control_refuses_any_change_in_input_count(self):
        with patch("iraa.grant_counts._count", return_value=129), self.assertRaises(ValueError):
            grant_counts.calibrate(self.budget, self.plan.root, 0)
        self.assertEqual(self.budget.status()["held"], CONTEXT)
        with self.assertRaisesRegex(ValueError, "unknown count"):
            self.budget.eligible()

    def test_calibration_counts_inputs_separately(self):
        with patch("iraa.grant_counts._count", return_value=130):
            grant_counts.calibrate(self.budget, self.plan.root, 0)
        self.assertEqual(self.budget.status()["held"], 130)
        self.assertEqual(self.budget.status()["measured"], 360)
        grant_counts.verify(self.budget, [(self.plan.root, 0)])

    def test_no_http_or_response_errors_and_no_cross_status_duplicates(self):
        self.initialize()
        q = self.failure(OSError())
        for status in ("http_400", "envelope"):
            ticket = self.budget.reserve(q.signature, q.actor.effort)
            self.budget.hold(ticket, status)
        with patch("iraa.grant_counts._count", side_effect=AssertionError), self.assertRaises(ValueError):
            grant_counts.measure(self.budget, self.plan.root, 1)
        self.assertEqual(self.budget.status()["full_context_holds"], 3 * CONTEXT)
        with self.assertRaises(ValueError):
            self.budget.begin_count(ticket, q, "signature")

    def test_count_outage_retains_two_whole_reservations_and_prevents_retry(self):
        self.initialize()
        self.failure(OSError())
        with (
            patch("iraa.grant_counts._count", side_effect=ProviderError("unavailable")),
            self.assertRaises(ProviderError),
        ):
            grant_counts.measure(self.budget, self.plan.root, 1)
        self.assertEqual(self.budget.status()["held"], 2 * CONTEXT + 130)
        with self.assertRaises(ValueError):
            self.budget.eligible()
        with self.assertRaises(ValueError):
            grant_counts.verify(self.budget, [(self.plan.root, 0), (self.plan.root, 1)])

    def test_count_and_generation_both_require_a_full_context(self):
        self.initialize()
        q = self.failure(TimeoutError())
        ticket = self.budget.eligible()[q.signature]
        while self.budget.status()["remaining"] >= CONTEXT:
            self.budget.reserve("busy", "low")
        with self.assertRaisesRegex(ValueError, "full context"):
            self.budget.begin_count(ticket, q, "name")
        with self.assertRaisesRegex(ValueError, "full context"):
            self.budget.reserve("another", "low")

    def test_count_request_is_non_generating_and_discards_error_body(self):
        body = grant_counts._body(self.control)
        with patch("iraa.grant_counts.HTTPSConnection") as connection:
            instance = connection.return_value
            result = instance.getresponse.return_value
            result.status = 403
            with self.assertRaisesRegex(ProviderError, "HTTP 403"):
                grant_counts._count(body, b"credential")
            result.read.assert_not_called()
            self.assertEqual(instance.request.call_args.args, ("POST", "/v1/responses/input_tokens"))
            self.assertEqual(connection.call_args.args, ("api.openai.com",))
            result.status = 200
            result.read.return_value = b'{"object":"response.input_tokens","input_tokens":50}'
            self.assertEqual(grant_counts._count(body, b"credential"), 50)
            for data in (b"credential", b'{"object":"response.input_tokens","input_tokens":true}', b"{}"):
                result.read.return_value = data
                with self.assertRaisesRegex(ProviderError, "unusable count"):
                    grant_counts._count(body, b"credential")
