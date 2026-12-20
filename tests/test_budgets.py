import json
import tempfile
import unittest
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import budget_study as study
from iraa import evidence
from iraa.cli import dispatch, parser
from iraa.domain import digest, encode
from iraa.fieldwork import field_cases
from iraa.transport import Output, ProviderError
from tests.test_transfer import resolve
from tests.test_trial import MODEL, OTHER


class BudgetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "test"
        self.spec = study.freeze(self.folder, MODEL, (101,))
        self.answers = {digest(c.facts): c for c in field_cases(101)}
        self.run_model = Mock(side_effect=self.answer)
        self.progress = Mock()

    def answer(self, request, remaining_ms):
        case = self.answers[digest(request.context["facts"])]
        if request.stage == "write":
            if request.token_limit == 1024:
                return Output("{", 1, 1024, "length")
            return Output(encode({"writes": [asdict(w) for w in case.alternatives[0]]}), 1, 16, "stop")
        reply = {"status": "blocked" if case.blocker else "done", "reason": case.blocker or "none"}
        return Output(encode(reply), 1, 8, "stop")

    def finish(self):
        return study.complete(self.spec, self.run_model, resolve, self.progress)

    def test_paired_generation_and_no_drift_in_limits(self):
        self.assertEqual(study.load(self.folder), self.spec)
        schedule = self.spec.design.schedule()
        conditions = defaultdict(list)
        seeds = defaultdict(set)
        for trial in schedule:
            conditions[trial.case.id].append((trial.limits.per_call, trial.limits.generated))
            seeds[trial.case.id].add(trial.seed(0, "write"))
            self.assertEqual((trial.mode, trial.worker, trial.limits.elapsed_ms), ("single", MODEL, 120_000))
        self.assertEqual(len(conditions), 20)
        for key, levels in conditions.items():
            self.assertEqual(len(seeds[key]), 1)
            self.assertEqual(sorted(levels), [(1024, 3072), (2048, 3072), (4096, 8192)])
        self.assertGreater(len({t.limits.per_call for t in schedule[:20]}), 1)

    def test_exact_matches_and_replay(self):
        receipt = self.finish()
        self.assertEqual(receipt["new_trials"], 60)
        self.assertEqual(receipt["coverage"], {"finished": 60})
        self.assertEqual(self.run_model.call_count, 120)
        results = json.loads((self.folder / "results.json").read_text())
        self.assertEqual(results["levels"]["1024"]["trials_truncated"], 20)
        self.assertEqual(results["levels"]["1024"]["all"]["verified"], 0)
        for key in ("2048", "4096"):
            self.assertEqual(results["levels"][key]["all"]["pairs_verified"], 10)
            changes = results["changes"][key]
            self.assertEqual(changes["pairs_gained"], 10)
            self.assertEqual(changes["cases_lost"], 0)
            self.assertEqual(changes["gained_from_truncated"], 20)
        with patch("iraa.ollama.infer") as backend, patch("iraa.ollama.resolve") as models:
            args = parser().parse_args(["budgets", str(self.folder), "--verify"])
            self.assertEqual(dispatch(args), {**receipt, "new_trials": 0})
            backend.assert_not_called()
            models.assert_not_called()
        (self.folder / "results.json").write_text("changed")
        with self.assertRaisesRegex(ValueError, "missing output"):
            dispatch(args)
        self.assertEqual(self.run_model.call_count, 120)

    def test_offline_partial_and_interruption_do_not_start_an_inference(self):
        partial = study.analyze(self.spec)
        self.assertEqual(partial["changes"], {})
        self.assertEqual(partial["ungraded"], 60)
        with self.assertRaisesRegex(ValueError, "missing trials"):
            study.complete(self.spec, self.run_model, resolve, self.progress, offline=True)
        with self.assertRaisesRegex(ValueError, "model identity"):
            study.complete(self.spec, self.run_model, lambda _: OTHER, self.progress)
        self.spec.file(0).write_text('{"start":')
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.finish()
        self.run_model.assert_not_called()

    def test_provider_failure_stays_ungraded_and_withholds_comparison(self):
        self.run_model.side_effect = ProviderError("stopped")
        with self.assertRaises(ProviderError):
            self.finish()
        self.run_model.side_effect = self.answer
        self.assertEqual(self.finish()["new_trials"], 59)
        data = study.analyze(self.spec)
        self.assertEqual(data["coverage"], {"provider_error": 1, "finished": 59})
        self.assertFalse(data["changes"])

    def test_budget_or_transcript_changes_are_detected(self):
        first = self.spec.design.schedule()[0]
        evidence._record(self.spec, 0, first, self.run_model)
        row = self.spec.file(0)
        row.write_text(row.read_text().replace('"seal":"', '"seal":"modified'))
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            self.finish()
        self.assertEqual(self.run_model.call_count, 2)
        manifest = self.folder / "budget.json"
        data = json.loads(manifest.read_text())
        data["manifest"]["levels"][1]["per_call"] += 1
        manifest.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "budget plan"):
            study.load(self.folder)

    def test_cli_freeze_only(self):
        base = ["budgets", str(self.folder.parent / "new")]
        with patch("iraa.ollama.infer") as backend, patch("iraa.ollama.resolve", return_value=MODEL):
            frozen = dispatch(parser().parse_args([*base, "--model", "local", "--freeze-only"]))
            self.assertEqual(frozen["planned"], 180)
            partial = dispatch(parser().parse_args([*base, "--report"]))
            self.assertEqual(partial["coverage"], {"missing": 180})
            with self.assertRaises(ValueError):
                dispatch(parser().parse_args([*base, "--resume", "--seed", "1"]))
            backend.assert_not_called()
