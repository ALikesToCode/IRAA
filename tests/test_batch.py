import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iraa import batch
from iraa.cli import dispatch, parser
from iraa.transport import ProviderError
from tests.test_evidence import infer
from tests.test_trial import MODEL


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.backend = self.enterContext(patch("iraa.cli.ollama.infer", side_effect=infer))
        self.lookup = self.enterContext(patch("iraa.cli.ollama.resolve", return_value=MODEL))
        self.enterContext(patch("iraa.cli._progress"))
        self.enterContext(patch("iraa.evidence.monotonic_ns", return_value=1234))

    def call(self, command, folder, *flags):
        return dispatch(parser().parse_args([command, str(self.root / folder), *flags]))

    def test_pause_between_assignments_keeps_exact_evidence(self):
        for kind in ("reviews", "budgets", "shifts", "worksheets", "benchmark"):
            with self.subTest(kind=kind):
                frozen = self.call(kind, kind, "--model", MODEL.label, "--seed", "7", "--freeze-only")
                clone = kind + "-uninterrupted"
                shutil.copytree(self.root / kind, self.root / clone)
                with patch("iraa.batch.monotonic", side_effect=[1, 2, 5]):
                    first = self.call(kind, kind, "--resume", "--batch-seconds", "4", "--limit", "10")
                self.assertEqual(first["status"], "paused")
                self.assertEqual(first["new_assignments"], 2)
                self.assertEqual(first["remaining"], frozen["planned"] - 2)
                self.assertFalse((self.root / kind / "receipt.json").exists())
                next_batch = self.call(kind, kind, "--resume", "--limit", "1")
                self.assertEqual(next_batch["remaining"], first["remaining"] - 1)
                self.call(kind, kind, "--resume", "--limit", str(next_batch["remaining"]))
                self.call(kind, clone, "--resume")
                self.call(kind, kind, "--verify")
                self.assertEqual(self.files(kind), self.files(clone))

    def files(self, folder):
        root = self.root / folder
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def test_worker_pause_retains_both_turns_and_prevents_early_export(self):
        data = self.call("study", "work", "--model", MODEL.label, "--mode", "single", "--limit", "1")
        self.assertEqual(self.backend.call_count, 2)
        self.assertEqual(data["coverage"], {"finished": 1, "missing": 89})
        with self.assertRaisesRegex(ValueError, "missing"):
            self.call("study", "work", "--verify")
        self.assertEqual(self.call("study", "work", "--resume")["new_trials"], 89)
        self.assertEqual(self.backend.call_count, 180)

    def test_last_seal_exports_even_when_time_is_up(self):
        def finish(emit):
            emit(1, 2, "finished")
            return {"status": "exported"}

        with patch("iraa.batch.monotonic", side_effect=[1, 3]):
            result = batch.run(finish, lambda *_: None, lambda: {"remaining": 0}, limit=None, seconds=2)
        self.assertEqual(result["status"], "exported")

    def test_deadline_does_not_hide_a_provider_error(self):
        self.backend.side_effect = ProviderError("unavailable")
        with patch("iraa.batch.monotonic", side_effect=[1, 3]), self.assertRaises(ProviderError):
            self.call("reviews", "err", "--model", MODEL.label, "--seed", "7", "--batch-seconds", "1")
        self.assertEqual(self.call("reviews", "err", "--report")["coverage"]["provider_error"], 1)
        self.assertEqual(self.backend.call_count, 1)

    def test_invalid_limits_rejected_before_freeze_or_lookup(self):
        for kind in ("study", "reviews", "budgets", "worksheets", "shifts", "benchmark"):
            for flags in (
                ("--model", MODEL.label, "--limit", "0"),
                ("--verify", "--batch-seconds", "5"),
                ("--resume", "--batch-seconds", "-1"),
            ):
                with (
                    self.subTest(kind=kind, flags=flags),
                    self.assertRaisesRegex(ValueError, "positive batch"),
                ):
                    self.call(kind, kind, *flags)
        for flags in (("--report",), ("--model", MODEL.label, "--freeze-only")):
            with self.assertRaisesRegex(ValueError, "positive batch"):
                self.call("reviews", "empty", *flags, "--limit", "2")
        self.assertEqual(list(self.root.iterdir()), [])
        self.lookup.assert_not_called()
        self.backend.assert_not_called()
