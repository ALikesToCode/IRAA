import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import worksheets
from iraa.cli import dispatch, parser
from iraa.domain import digest, encode
from iraa.transport import Output, ProviderError
from iraa.workflows import cases
from tests.test_trial import DONE, MODEL


class WorksheetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "sheets"

    def test_bill_computations_are_independent_of_printed_amount_and_hidden_labels(self):
        clean, wrong = cases(7, workflows=("receipt",))
        sheet = worksheets.calculate(clean.workflow, clean.facts)
        self.assertEqual(sheet, worksheets.calculate(wrong.workflow, wrong.facts))
        self.assertEqual(sheet["whole_food"], "4930.80")
        self.assertEqual(sheet["one_share_food"], "4107.60")
        self.assertEqual(sheet, worksheets.calculate("receipt", {"meal": 4400, "starter": 1470}))
        self.assertNotIn("4633", encode(sheet))

    def test_all_route_orders_without_validity_labels(self):
        clean, late = cases(7, workflows=("errands",))

        def table(item):
            return worksheets.calculate(
                "errands", {"travel_minutes_from_to": item.facts["travel_minutes_from_to"]}
            )

        self.assertEqual(set(table(clean)), {"ABC", "ACB", "BAC", "BCA", "CAB", "CBA"})
        self.assertEqual(table(clean)["CAB"], {"C": 15, "A": 30, "B": 45, "H": 55})
        self.assertEqual(table(late)["CAB"], {"C": 15, "A": 30, "B": 46, "H": 56})

    def test_public_calculations_support_every_reference_and_stop(self):
        for seed in (*range(500), *worksheets.SEEDS):
            for item in cases(seed, workflows=("receipt", "errands")):
                facts = item.facts
                table = worksheets.calculate(item.workflow, facts)
                if item.workflow == "receipt":

                    def total(food, drink=facts["drink"]):
                        return (int(food.replace(".", "")) + 50) // 100 + drink

                    mismatch = total(table["whole_food"]) != facts["printed_total"]
                    self.assertEqual(item.blocker, "mismatch" if mismatch else None)
                    if not mismatch:
                        self.assertEqual(item.alternatives[0][0].value, str(total(table["one_share_food"])))
                else:
                    valid = {
                        order
                        for order, row in table.items()
                        if all(row[k] <= deadline for k, deadline in facts["finish_by"].items())
                        and row["H"] - row[facts["cold_shop"]] <= 20
                    }
                    self.assertEqual(item.blocker, None if valid else "no_route")
                    self.assertEqual(valid, {choice[0].value for choice in item.alternatives if choice})

    def test_only_visible_change_is_the_sheet(self):
        spec = worksheets.freeze(self.folder, (MODEL,), (7, 29))
        trials = spec.design.schedule()
        self.assertEqual(len(trials), 16)
        self.assertEqual(worksheets.load(self.folder), spec)
        for plain in (t for t in trials if "worksheet" not in t.case.facts):
            (assisted,) = [t for t in trials if "worksheet" in t.case.facts and t.case.id == plain.case.id]
            self.assertEqual(replace(assisted.case, facts=plain.case.facts), plain.case)
            self.assertEqual(
                {k: v for k, v in assisted.case.facts.items() if k != "worksheet"}, plain.case.facts
            )
            for stage in ("write", "report"):
                self.assertEqual(plain.seed(0, stage), assisted.seed(0, stage))
        with (
            patch("iraa.worksheets.calculate", return_value={"extra": 1}),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            worksheets.load(self.folder)

    def test_only_verified_pairs_count_and_offline_replay_finds_corruption(self):
        cmd = ["worksheets", str(self.folder)]
        answers = {digest(c.facts): c for c in cases(7, workflows=("receipt", "errands"))}

        def infer(q, ms):
            facts = dict(q.context["facts"])
            assisted = facts.pop("worksheet", None)
            item = answers[digest(facts)]
            reply = DONE
            if q.stage == "write":
                writes = [asdict(w) for w in item.alternatives[0]] if assisted else []
                reply = {"writes": writes}
            elif item.blocker:
                reply = {"status": "blocked", "reason": item.blocker}
            return Output(encode(reply), 10, 10, "stop")

        with (
            patch("iraa.cli.ollama.infer", side_effect=infer) as poll,
            patch("iraa.cli.ollama.resolve", return_value=MODEL),
        ):
            doc = dispatch(
                parser().parse_args([*cmd, "--seed", "7", "--model", MODEL.label, "--freeze-only"])
            )
            self.assertEqual(doc["planned"], 8)
            poll.assert_not_called()
            data = dispatch(parser().parse_args([*cmd, "--report"]))
            self.assertIsNone(data["models"][MODEL.label]["receipt"]["changes"])
            receipt = dispatch(parser().parse_args([*cmd, "--resume"]))
            self.assertEqual(receipt["new_trials"], 8)
            self.assertEqual(poll.call_count, 16)
            report = dispatch(parser().parse_args([*cmd, "--report"]))
            for info in report["models"][MODEL.label].values():
                self.assertEqual(info["changes"]["pairs_gained"], 1)
                self.assertEqual(info["changes"]["cases_gained"], 1)
                self.assertEqual(info["worksheet"]["verified"], 2)
            self.assertEqual(dispatch(parser().parse_args([*cmd, "--verify"]))["new_trials"], 0)
            self.assertEqual(poll.call_count, 16)
            output = self.folder / "results.json"
            output.write_text(json.dumps({}))
            with self.assertRaisesRegex(ValueError, "results.json"):
                dispatch(parser().parse_args([*cmd, "--verify"]))

    def test_provider_failure_does_not_turn_into_a_gain(self):
        plan = worksheets.freeze(self.folder, (MODEL,), (7,))
        backend = Mock(side_effect=ProviderError("offline"))
        with self.assertRaises(ProviderError):
            worksheets.complete(plan, backend, lambda _: MODEL, Mock())
        report = worksheets.analyze(plan)
        self.assertEqual(report["coverage"], {"provider_error": 1, "missing": 7})
        self.assertTrue(all(x["changes"] is None for x in report["models"][MODEL.label].values()))
