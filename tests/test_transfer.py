import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, plan, policies, transfer
from iraa.cli import dispatch, parser
from iraa.domain import digest
from iraa.transport import ProviderError
from tests.test_evidence import infer
from tests.test_trial import MODEL, OTHER

WORKFLOWS = ("publication", "fleet-route", "receipt", "hindi", "review")


def resolve(label):
    return next(m for m in (MODEL, OTHER) if m.label == label)


def usage(scores, damage=0, claims=3, false=0, ms=100):
    return asdict(policies.TrainingCell(3, scores, damage, claims, false, ms))


class PolicyTest(unittest.TestCase):
    def test_routes_use_training_only_and_distinguish_quality_from_speed(self):
        evidence = {
            "a": {skill: usage(2, ms=200) for skill in policies.SKILLS},
            "b": {skill: usage(1, claims=6, false=2) for skill in policies.SKILLS},
        }
        evidence["b"]["planning"] = usage(3, claims=6)
        result = policies.choose(evidence)
        self.assertEqual(set(result["global"].values()), {"a"})
        self.assertEqual(set(result["fastest"].values()), {"b"})
        self.assertEqual(set(result["by_claims"].values()), {"b"})
        self.assertEqual(result["by_skill"]["planning"], "b")
        self.assertEqual(result["by_skill"]["records"], "a")

    def test_damage_claims_time_and_name_break_ties_in_order(self):
        cells = {
            key: dict.fromkeys(policies.SKILLS, item)
            for key, item in {
                "a": usage(1, damage=1, ms=1),
                "b": usage(1, false=1, ms=2),
                "c": usage(1, ms=3),
                "d": usage(1, ms=3),
                "e": usage(1, ms=4),
            }.items()
        }
        for rule in ("global", "by_skill"):
            self.assertEqual(set(policies.choose(cells)[rule].values()), {"c"})
        cells["b"]["planning"] = {**usage(1), "pairs": 2}
        with self.assertRaisesRegex(ValueError, "unmatched"):
            policies.choose(cells)
        del cells["b"]["planning"]
        with self.assertRaisesRegex(ValueError, "every skill"):
            policies.choose(cells)


class TransferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.destination = self.root / "second"
        self.training = plan.freeze(
            self.root / "first", plan.Design((MODEL, OTHER), modes=("single",), workflows=WORKFLOWS)
        )
        self.progress = Mock()

    def prepare(self):
        evidence.run_pending(self.training, infer, resolve, self.progress)
        return transfer.freeze(self.destination, self.training, (101,))

    def test_fit_fails_before_collection_or_with_missing_skills(self):
        with self.assertRaisesRegex(ValueError, "complete single-mode"):
            transfer.freeze(self.destination, self.training, (101,))
        self.assertFalse(self.destination.exists())
        small = plan.freeze(
            self.root / "small", plan.Design((MODEL, OTHER), modes=("single",), workflows=("receipt",))
        )
        evidence.run_pending(small, infer, resolve, self.progress)
        with self.assertRaisesRegex(ValueError, "complete single-mode"):
            transfer.freeze(self.destination, small, (101,))

    def test_cannot_train_on_development_or_probe(self):
        for label, workflow in (("development", "boundary"), ("evaluation", "training-sync")):
            study = plan.freeze(
                self.root / label,
                plan.Design(
                    (MODEL, OTHER),
                    modes=("single",),
                    split=label,
                    workflows=(workflow,),
                ),
            )
            evidence.run_pending(study, infer, resolve, self.progress)
            with self.assertRaises(ValueError):
                transfer.freeze(self.destination, study, (101,))

    def test_replay_selects_one_outcome_per_rule_and_reports_cost_separately(self):
        study = self.prepare()
        self.assertEqual(study, transfer.load(self.destination))
        schedule = study.design.schedule()
        self.assertEqual(len(schedule), 40)
        self.assertFalse({t.case.workflow for t in schedule} & set(WORKFLOWS))
        self.assertEqual(transfer.run_pending(study, infer, resolve, self.progress, limit=1), 1)
        partial = transfer.analyze(study)
        self.assertEqual(partial["ungraded"], 39)
        self.assertEqual(partial["measured_trials"], 1)
        self.assertNotIn("rules", partial)
        self.assertEqual(transfer.run_pending(study, infer, resolve, self.progress), 39)
        self.assertEqual(transfer.run_pending(study, infer, resolve, self.progress), 0)
        data = dispatch(parser().parse_args(["report", str(self.destination)]))
        result = data["transfer"]
        self.assertEqual(result["status"], "diagnostic_only")
        self.assertEqual(result["measurement_usage"]["calls"], 80)
        self.assertEqual(result["choices"], study.choices)
        self.assertEqual(len(result["contrasts"]), 6)
        for stats in result["rules"].values():
            self.assertEqual(stats["usage"]["calls"], 40)
            self.assertEqual(stats["pairs"], 10)
            self.assertEqual(stats["planned"], 20)

    def test_dashboard_includes_rules_only_after_all_workers_finish(self):
        study = self.prepare()
        destination = str(self.destination)
        page = self.root / "partial.html"
        dispatch(parser().parse_args(["dashboard", destination, str(page)]))
        self.assertIn("Comparison withheld. 40 assignments", page.read_text())
        self.assertNotIn("Most done claims", page.read_text())
        transfer.run_pending(study, infer, resolve, self.progress)
        for compact in (True, False):
            page = self.root / f"result-{compact}.html"
            options = ["--compact"] if compact else []
            dispatch(parser().parse_args(["dashboard", destination, str(page), *options]))
            html = page.read_text()
            self.assertIn("Most done claims", html)
            self.assertIn("won 0 workflows, lost 0 and tied 10", html)
            self.assertEqual("Which model did each rule choose?" in html, not compact)
            self.assertEqual("80 calls" in html, not compact)
            self.assertEqual("<fieldset>" in html, not compact)
            self.assertNotIn("Comparison withheld", html)

    def test_changed_selection_is_rejected_even_if_the_document_is_rehashed(self):
        self.prepare()
        path = self.destination / "transfer.json"
        data = json.loads(path.read_text())
        data["manifest"]["choices"]["global"]["records"] = "unassigned@high"
        data["sha256"] = digest(data["manifest"])
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "changed transfer"):
            transfer.load(self.destination)

    def test_recompute_choices_and_inputs_from_the_original_traces(self):
        study = self.prepare()
        args = parser().parse_args(["check-training", str(study.root), str(self.training.root)])
        self.assertEqual(dispatch(args)["choices"], study.choices)
        other = plan.freeze(self.root / "other", self.training.design)
        with self.assertRaisesRegex(ValueError, "wrong training study"):
            transfer.check_training(study, other)
        path = self.destination / "transfer.json"
        data = json.loads(path.read_text())
        for value in ("", "x" * 64, "a" * 63, None, "e" * 64):
            data["manifest"]["training"]["observations"] = value
            data["sha256"] = digest(data["manifest"])
            path.write_text(json.dumps(data))
            if value == "e" * 64:
                with self.assertRaisesRegex(ValueError, "training evidence"):
                    dispatch(args)
            else:
                with self.assertRaisesRegex(ValueError, "invalid training observations digest"):
                    transfer.load(self.destination)

    def test_wrong_model_or_outage_cannot_produce_extra_attempts(self):
        study = self.prepare()
        backend = Mock(side_effect=ProviderError("offline"))
        with self.assertRaisesRegex(ValueError, "model changed"):
            transfer.run_pending(study, backend, lambda _: replace(MODEL, backend="changed"), self.progress)
        backend.assert_not_called()
        with self.assertRaises(ProviderError):
            transfer.run_pending(study, backend, resolve, self.progress)
        self.assertEqual(backend.call_count, 1)
        reservation = study.file(0).read_bytes()
        self.assertEqual(transfer.run_pending(study, infer, resolve, self.progress), 39)
        self.assertEqual(study.file(0).read_bytes(), reservation)
        self.assertEqual(transfer.analyze(study)["ungraded"], 1)
