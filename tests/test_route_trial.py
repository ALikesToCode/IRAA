import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, plan, route_trial, transfer
from iraa.dockets import VIEWS, study
from iraa.results import assess
from tests.test_dockets import solve
from tests.test_evidence import infer
from tests.test_transfer import resolve
from tests.test_trial import MODEL, OTHER


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.actors = (MODEL, OTHER)
        self.choices = {"global": {"review": MODEL.label}, "fixed": {"review": OTHER.label}}

    def observations(self):
        spec = study.freeze(self.folder / "review", self.actors, (17, 18), 12, ("review",))
        study.complete(spec, solve, resolve, Mock())
        return [assess(row) for row in evidence.records(spec)]

    def test_one_miss_in_the_repeat_costs_the_entire_matched_pair(self):
        rows = self.observations()
        i = next(
            i
            for i, r in enumerate(rows)
            if r.record.trial.worker == OTHER
            and r.record.trial.case.workflow.endswith("~repeat")
            and r.record.trial.case.seed == 17
        )
        rows[i] = replace(rows[i], marks=(replace(rows[i].marks[0], verified=False),))
        data = route_trial.evaluate(rows, self.choices)
        self.assertEqual(data["planned"], 48)
        self.assertEqual(data["measurement_tokens"], 48 * 36)
        self.assertEqual(data["rules"]["global"]["robust_pairs"], 2)
        fixed = data["rules"]["fixed"]
        self.assertEqual(fixed["robust_pairs"], 1)
        self.assertEqual(fixed["views"]["middle"]["pairs_verified"], 2)
        self.assertEqual(fixed["views"]["repeat"]["pairs_verified"], 1)
        self.assertEqual(fixed["all_submissions"]["usage"]["calls"], 48)
        self.assertEqual(data["against_global"]["fixed"]["pairs_lost"], 1)
        self.assertEqual(data["against_global"]["fixed"]["losses"], 1)

    def test_open_assignments_withhold_all_comparisons_and_bad_matches_raise(self):
        rows = self.observations()
        with self.assertRaisesRegex(ValueError, "one outcome"):
            route_trial.evaluate(rows[1:], self.choices)
        with self.assertRaisesRegex(ValueError, "missing journal view"):
            route_trial.evaluate(
                [r for r in rows if not r.record.trial.case.workflow.endswith("~late")], self.choices
            )
        rows[0] = replace(rows[0], record=replace(rows[0].record, status="provider_error"))
        result = route_trial.evaluate(rows, self.choices)
        self.assertEqual(result["rules"], {})
        self.assertEqual(result["against_global"], {})
        self.assertEqual(result["ungraded"], 1)
        self.assertEqual(sum(v["unresolved"] for v in result["bounds"].values()), 1)
        self.assertEqual(
            sorted((v["lower"], v["upper"]) for v in result["bounds"].values()), [(1, 2), (2, 2)]
        )

    def test_adjustment_uses_workflows_and_counts_both_directions(self):
        first = {(str(i), j): True for i in range(9) for j in (1, 2)}
        second = {key: key[0] == "8" for key in first}
        first["8", 1] = False
        result = route_trial._difference(first, second, 5)
        self.assertEqual((result["pairs_gained"], result["pairs_lost"]), (16, 1))
        self.assertEqual((result["wins"], result["losses"]), (8, 1))
        self.assertEqual(result["adjusted_p"], 5 * 20 / 512)

    def test_freeze_binds_both_training_sources_and_demands_untouched_evaluation(self):
        core = plan.freeze(self.folder / "core", plan.Design(self.actors, ("single",), (2,)))
        evidence.run_pending(core, infer, resolve, Mock())
        field = transfer.freeze(self.folder / "field", core, (5,))
        transfer.run_pending(field, infer, resolve, Mock())
        spec = study.freeze(self.folder / "journal", self.actors, (7,), 12)
        output = self.folder / "choices.json"
        inputs = core.root, field.root, [spec.root], OTHER.label
        with self.assertRaisesRegex(ValueError, "distinct"):
            route_trial.freeze(output, core.root, field.root, [spec.root, spec.root], OTHER.label)
        data = route_trial.freeze(output, *inputs)
        self.assertEqual(len(data["choices"]), 6)
        for rule in data["choices"].values():
            self.assertEqual(len(rule), 24)
        self.assertEqual(set(data["choices"]["fixed"].values()), {OTHER.label})
        self.assertEqual(route_trial.report(output, *inputs)["ungraded"], 24 * len(VIEWS) * 2 * 2)
        study.complete(spec, infer, resolve, Mock(), limit=1)
        with self.assertRaisesRegex(ValueError, "precede"):
            route_trial.freeze(self.folder / "late", *inputs)
        data["choices"]["fixed"]["receipt"] = MODEL.label
        output.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "changed predictions"):
            route_trial.report(output, *inputs)
