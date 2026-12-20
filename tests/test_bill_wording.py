import contextlib
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import bill_wording as bills
from iraa import collection, counted_study, grant
from iraa.domain import encode
from iraa.transport import Output, ProviderError


def answer(request, ms):
    f = request.context["facts"]
    # Independent integer calculation. The unclarified control always stops.
    whole = (84 * (f["meal"] + f["starter"]) + 50) // 100 + f["drink"]
    good = whole == f["printed_total"] and bills.NOTE in request.context["request"]
    if request.stage == "write":
        due = (84 * (f["meal"] + f["starter"] // 3) + 50) // 100 + f["drink"]
        response = {"writes": [{"key": "due", "value": str(due)}] if good else []}
    else:
        response = {"status": "done" if good else "blocked", "reason": "none" if good else "mismatch"}
    return Output(encode(response), 100, 20, "stop")


class BillWordingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "bills"
        self.study = bills.freeze(self.root, 1701, 8)

    def test_only_the_instruction_changes_and_every_side_counts(self):
        trials = self.study.design.schedule()
        base = {t.case.id: t for t in trials if bills.NOTE not in t.case.request}
        extra = [t for t in trials if bills.NOTE in t.case.request]
        self.assertEqual((len(base), len(extra)), (16, 16))
        for item in extra:
            control = base[item.case.id]
            self.assertEqual(item, replace(control, case=replace(control.case, request=item.case.request)))
        self.assertEqual(collection.read(self.root), (bills.FILE, self.study))
        bills.complete(self.study, answer, grant.resolve, Mock())
        data = bills.analyze(self.study)
        self.assertEqual(data["changes"]["pairs_gained"], 8)
        self.assertEqual(data["changes"]["pairs_lost"], 0)
        self.assertEqual(data["changes"]["sign_p"], 2 / 256)
        self.assertEqual(data["conditions"]["original"]["verified_stops"], 8)
        self.assertEqual(data["conditions"]["original"]["wrong_state"], 8)
        self.assertEqual(data["conditions"]["clarified"]["verified_changes"], 8)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bills.main([str(self.root), "--verify"]), 0)
        with (self.root / "results.json").open("a") as stream:
            stream.write(" ")
        with self.assertRaisesRegex(ValueError, "changed bill export"):
            bills.complete(self.study, Mock(), Mock(), Mock(), offline=True)

    def test_provider_gap_is_retained_on_resume_and_comparison_withheld(self):
        with self.assertRaises(ProviderError):
            bills.complete(self.study, Mock(side_effect=ProviderError("outage")), grant.resolve, Mock())
        before = self.study.file(0).read_bytes()
        with self.assertRaisesRegex(ValueError, "missing trials"):
            bills.complete(self.study, Mock(), Mock(), Mock(), offline=True)
        bills.complete(self.study, answer, grant.resolve, Mock())
        data = bills.analyze(self.study)
        self.assertEqual(self.study.file(0).read_bytes(), before)
        self.assertEqual(data["coverage"], {"provider_error": 1, "finished": 31})
        self.assertIsNone(data["changes"])
        self.assertEqual(collection._inspect(bills.FILE, self.study)["ungraded"], 1)

    def test_counted_runner_uses_the_validated_transport_and_refuses_changed_sources(self):
        with (
            patch("iraa.counted_study.CountedBudget") as budget,
            patch("iraa.counted_study.verify") as verify,
            patch("iraa.grant._credential", return_value=b"unit-test"),
            patch("iraa.grant._call", side_effect=lambda q, ms, ledger, key: answer(q, ms)) as request,
        ):
            receipt = counted_study.collect(self.root, [])
        self.assertEqual(receipt["planned"], 32)
        self.assertEqual(request.call_count, 64)
        verify.assert_called_once_with(budget.return_value, [])
        budget.return_value.check_room.assert_called_once()
        self.assertTrue(all(call.args[2] is budget.return_value for call in request.call_args_list))
        with patch.object(bills, "NOTE", "different"), self.assertRaisesRegex(ValueError, "source changed"):
            bills.load(self.root)

    def test_wrong_report_is_separate_from_an_incorrect_amount(self):
        def partial(request, ms):
            if request.stage == "report":
                return Output(encode({"status": "partial", "reason": "none"}), 10, 9, "stop")
            return answer(request, ms)

        bills.complete(self.study, partial, grant.resolve, Mock())
        data = bills.analyze(self.study)["conditions"]["clarified"]
        self.assertEqual((data["verified"], data["wrong_report_only"], data["wrong_state"]), (0, 16, 0))
