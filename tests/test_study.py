import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import evidence, plan, study
from iraa.cli import dispatch, main, parser
from iraa.transport import ProviderError
from tests.test_evidence import infer
from tests.test_transfer import WORKFLOWS, resolve
from tests.test_trial import MODEL, OTHER


class StudyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"
        self.study_plan = plan.freeze(
            self.root, plan.Design((MODEL,), ("single",), split="development", workflows=("boundary",))
        )
        self.backend = Mock(side_effect=infer)
        self.progress = Mock()

    def finish(self, *, offline=False):
        return study.complete(self.study_plan, self.backend, resolve, self.progress, offline=offline)

    def test_new_study_freezes_standard_seeds_and_verify_never_uses_provider(self):
        folder = self.root.parent / "full"
        with (
            patch("iraa.ollama.infer", self.backend),
            patch("iraa.ollama.resolve", return_value=MODEL),
            redirect_stderr(io.StringIO()),
        ):
            data = dispatch(
                parser().parse_args(["study", str(folder), "--model", "local", "--mode", "single"])
            )
        self.assertEqual(data["new_trials"], 90)
        self.assertEqual(plan.load(folder).design.seeds, (7, 29, 53))
        self.assertEqual(self.backend.call_count, 180)
        self.assertEqual(len(json.loads((folder / "results.json").read_text())["trials"]), 90)
        self.assertIn(data["plan_sha256"], (folder / "overview.html").read_text())
        self.assertEqual(len(data["transcripts_sha256"]), 64)
        with patch("iraa.ollama.infer") as backend, patch("iraa.ollama.resolve") as resolver:
            checked = dispatch(parser().parse_args(["study", str(folder), "--verify"]))
            self.assertEqual(checked, {**data, "new_trials": 0})
            backend.assert_not_called()
            resolver.assert_not_called()

    def test_resume_reuses_only_complete_identical_files(self):
        evidence.run_pending(self.study_plan, infer, resolve, self.progress, 1)
        data = self.finish()
        self.assertEqual(data["new_trials"], 1)
        self.assertEqual(self.backend.call_count, 2)
        self.assertEqual(self.finish(), {**data, "new_trials": 0})
        self.assertEqual(self.backend.call_count, 2)
        page = self.root / "overview.html"
        page.write_text("keep")
        for offline in (False, True):
            with self.assertRaisesRegex(ValueError, "overview.html"):
                self.finish(offline=offline)
            self.assertEqual(page.read_text(), "keep")

    def test_no_replacement_or_new_inference_when_existing_export_has_missing_trials(self):
        with self.assertRaisesRegex(ValueError, "2 trials missing"):
            self.finish(offline=True)
        (self.root / "results.json").write_text("prior")
        with self.assertRaisesRegex(ValueError, "2 trials missing"):
            self.finish()
        self.backend.assert_not_called()
        self.assertEqual((self.root / "results.json").read_text(), "prior")
        self.assertFalse((self.root / "receipt.json").exists())

    def test_changed_evidence_blocks_remaining_inference(self):
        evidence.run_pending(self.study_plan, infer, resolve, self.progress, 1)
        path = self.study_plan.file(0)
        path.write_text(path.read_text().replace('"seal":"', '"seal":"changed'))
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            self.finish()
        self.backend.assert_not_called()

    def test_interrupted_reservation_remains_unrepeated_and_unexported(self):
        self.study_plan.file(0).write_text('{"start":')
        with self.assertRaisesRegex(ValueError, "interrupted or active"):
            self.finish()
        self.assertEqual(self.backend.call_count, 2)
        self.assertEqual(self.study_plan.file(0).read_text(), '{"start":')
        self.assertFalse((self.root / "receipt.json").exists())

    def test_outage_is_retained_and_exit_status_flags_partial_coverage(self):
        with self.assertRaises(ProviderError):
            evidence.run_pending(
                self.study_plan, Mock(side_effect=ProviderError("down")), resolve, self.progress
            )
        receipt = self.finish()
        self.assertEqual(receipt["coverage"], {"provider_error": 1, "finished": 1})
        self.assertEqual(receipt["ungraded"], 1)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["study", str(self.root), "--verify"]), 1)
        with self.assertRaisesRegex(ValueError, "only to a new core study"):
            dispatch(parser().parse_args(["study", str(self.root), "--mode", "team", "--resume"]))

    def test_transfer_pins_choices_and_verifies_its_own_dashboard(self):
        first = plan.freeze(
            self.root.parent / "first", plan.Design((MODEL, OTHER), ("single",), workflows=WORKFLOWS)
        )
        evidence.run_pending(first, infer, resolve, self.progress)
        folder = self.root.parent / "field"
        args = parser().parse_args(["study", str(folder), "--transfer-from", str(first.root)])
        with (
            patch("iraa.ollama.infer", self.backend),
            patch("iraa.ollama.resolve", resolve),
            redirect_stderr(io.StringIO()),
        ):
            result = dispatch(args)
        self.assertEqual(result["new_trials"], 120)
        self.assertIn("Most done claims", (folder / "compact.html").read_text())
        checked = dispatch(parser().parse_args(["study", str(folder), "--verify"]))
        self.assertEqual(checked["files"], result["files"])
