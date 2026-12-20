import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import budget_study, evidence, plan, recurring, transfer
from iraa.results import assess
from tests.test_evidence import infer
from tests.test_results import fake_family
from tests.test_transfer import WORKFLOWS, resolve
from tests.test_trial import MODEL, OTHER


def jobs(flip=False, repeat=False):
    groups = {m.label: [] for m in (MODEL, OTHER)}
    for model in (MODEL, OTHER):
        for job in ("a", "b"):
            for seed in (7, 29, 53):
                wins = (model == MODEL) == (job == "a")
                if flip and seed == 53:
                    wins = not wins
                for row in fake_family(job, model, wins, seed):
                    trial = row.record.trial
                    duplicate = repeat and job == "a" and seed == 53 and trial.case.variant == 0
                    case = replace(trial.case, request=f"{job} {7 if duplicate else seed}")
                    groups[model.label].append(assess(replace(row.record, trial=replace(trial, case=case))))
    return groups


class RecurringTest(unittest.TestCase):
    def test_whole_seed_excluded_across_jobs_and_hindsight_is_separate(self):
        data = recurring.analyze(jobs())
        changed = recurring.analyze(jobs(flip=True))
        self.assertEqual(data["folds"]["53"], changed["folds"]["53"])
        self.assertEqual(data["rules"]["overall"]["passed"], 3)
        self.assertEqual(data["rules"]["skill"]["passed"], 3)
        self.assertEqual(data["rules"]["job"]["passed"], 6)
        self.assertEqual(data["rules"]["screened"]["calls"], 24)
        self.assertEqual(changed["rules"]["screened"]["dispatched"], 2)
        self.assertEqual(changed["rules"]["screened"]["passed"], 0)
        self.assertEqual(changed["rules"]["screened"]["held"], 4)
        hindsight = changed["hindsight"]
        self.assertEqual([hindsight[k] for k in ("fixed", "per_job", "per_pair")], [3, 4, 6])
        self.assertEqual(hindsight["sole_successes"], {MODEL.label: 3, OTHER.label: 3})

    def test_one_overlapping_opening_removes_whole_pair_for_every_setting(self):
        data = recurring.analyze(jobs(repeat=True))
        fold = data["folds"]["53"]
        self.assertEqual(fold["excluded_overlaps"], [("a", 7)])
        self.assertEqual(fold["workflows"]["a"]["training_seeds"], [29])
        self.assertEqual(fold["workflows"]["b"]["training_seeds"], [7, 29])
        self.assertIsNone(fold["workflows"]["a"]["choices"]["screened"])
        # When 29 is held out, both other training pairs remain but they share a prompt.
        self.assertIsNone(data["folds"]["29"]["workflows"]["a"]["choices"]["screened"])
        self.assertEqual(data["rules"]["screened"]["dispatched"], 3)

    def test_ungraded_suppresses_choices_and_budget_stays_in_denominator(self):
        groups = jobs()
        row = groups[MODEL.label][0]
        groups[MODEL.label][0] = assess(replace(row.record, status="missing", capture=None))
        self.assertEqual(recurring.analyze(groups)["status"], "withheld")
        self.assertNotIn("hindsight", recurring.analyze(groups))
        groups[MODEL.label][0] = assess(replace(row.record, status="budget"))
        data = recurring.analyze(groups)
        self.assertEqual(data["settings"][MODEL.label]["passed"], 2)
        self.assertEqual(data["hindsight"]["per_pair"], 5)
        self.assertEqual(data["rules"]["job"]["assigned"], 6)

    def test_inputs_and_providers_must_match(self):
        groups = jobs()
        rows = groups[OTHER.label]
        for i, r in enumerate(rows):
            worker = replace(OTHER, backend="second")
            rows[i] = assess(replace(r.record, trial=replace(r.record.trial, worker=worker)))
        with self.assertRaisesRegex(ValueError, "backends"):
            recurring.analyze(groups)
        groups = jobs()
        row = groups[MODEL.label][0]
        trial = replace(row.record.trial, case=replace(row.record.trial.case, request="different"))
        groups[MODEL.label][0] = assess(replace(row.record, trial=trial))
        with self.assertRaisesRegex(ValueError, "tasks or budgets"):
            recurring.analyze(groups)

    def test_plans_and_follow_up_presentations_replay_offline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            seeds = (7, 29, 53)
            design = plan.Design((MODEL, OTHER), modes=("single",), seeds=seeds, workflows=WORKFLOWS)
            study = plan.freeze(root / "first", design)
            self.assertEqual(recurring.replay([study.root])["status"], "withheld")
            evidence.run_pending(study, infer, resolve, Mock())
            self.assertEqual(recurring.replay([study.root])["assigned_per_setting"], 30)
            field = transfer.freeze(root / "field", study, (151, 157, 163))
            transfer.run_pending(field, infer, resolve, Mock())
            self.assertEqual(recurring.replay([field.root])["rules"]["job"]["assigned"], 30)
            a, b = [budget_study.freeze(root / m.name, m, seeds) for m in (MODEL, OTHER)]
            result = recurring.replay([a.root, b.root], 4096)
            self.assertEqual(result["limits"]["per_call"], 4096)
            self.assertEqual(result["assigned_per_setting"], 60)
            self.assertEqual(result["status"], "withheld")
            with self.assertRaisesRegex(ValueError, "duplicate allowance"):
                recurring.replay([a.root, a.root], 1024)
