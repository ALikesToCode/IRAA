import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from iraa import benchmark, guide
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.transport import Output, ProviderError
from tests.test_evidence import infer
from tests.test_trial import MODEL


class BenchmarkTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "experiment"
        self.make = ("--model", MODEL.label, "--seed", "7")
        self.backend = self.enterContext(patch("iraa.cli.ollama.infer", side_effect=infer))
        self.lookup = self.enterContext(patch("iraa.cli.ollama.resolve", return_value=MODEL))
        self.enterContext(patch("iraa.cli._progress"))

    def run_cli(self, *flags):
        args = parser().parse_args(["benchmark", str(self.root), *flags])
        return dispatch(args)

    def test_hosted_heading_and_legacy_receipts(self):
        hosted = replace(MODEL, backend="openai/responses")
        self.lookup.return_value = hosted
        self.assertEqual(self.run_cli(*self.make)["format"], "iraa-benchmark/2")
        page = (self.root / "guide.html").read_text()
        self.assertIn("Hosted model guide", page)
        self.assertIn("Hosted pilot", page)
        self.assertEqual(self.run_cli("--verify")["status"], "complete")

        self.root = self.root.parent / "legacy"
        spec = benchmark.freeze(self.root, (hosted,), (7,), retries=False)
        manifest = self.root / "benchmark.json"
        manifest.write_text(encode(replace(spec, version=1).document()))
        self.assertEqual(self.run_cli("--resume")["format"], "iraa-benchmark/1")
        self.assertIn("Local model guide", (self.root / "guide.html").read_text())
        self.assertEqual(self.run_cli("--verify")["status"], "complete")
        current = guide.render(guide.build([spec.work.root], spec.review.root))
        self.assertIn("Hosted model guide", current)
        manifest.write_text(encode(spec.document()))
        with self.assertRaisesRegex(ValueError, "changed benchmark output"):
            self.run_cli("--verify")

    def test_partial_capture_resumes_across_roles_and_verifies_offline(self):
        first = self.run_cli(*self.make, "--limit", "31")
        self.assertEqual(first["planned"], 86)
        self.assertEqual(first["status"], "paused")
        self.assertEqual(first["remaining"], 55)
        self.assertEqual(first["new_assignments"], 31)
        self.assertEqual(self.backend.call_count, 61)
        self.assertFalse((self.root / "guide.html").exists())
        self.assertEqual(self.run_cli("--report")["coverage"]["review"]["missing"], 55)
        with self.assertRaises(ValueError):
            self.run_cli("--verify")
        second = self.run_cli("--resume", "--limit", "55")
        self.assertEqual(second["new_assignments"], 55)
        self.assertEqual(second["status"], "complete")
        self.assertEqual(second["ungraded"], 0)
        self.assertEqual(self.backend.call_count, 116)
        self.assertIn("Review", (self.root / "guide.html").read_text())
        self.lookup.reset_mock()
        self.backend.reset_mock()
        fresh = self.run_cli("--verify")
        self.assertEqual(fresh["new_assignments"], 0)
        self.assertEqual(fresh["receipt_sha256"], second["receipt_sha256"])
        self.assertEqual(self.run_cli("--resume")["new_assignments"], 0)
        self.backend.assert_not_called()
        self.lookup.assert_not_called()
        (self.root / "guide.html").write_text("user copy")
        for flag in ("--verify", "--resume"):
            with self.assertRaisesRegex(ValueError, "guide.html"):
                self.run_cli(flag)
        self.assertEqual((self.root / "guide.html").read_text(), "user copy")

    def test_both_plans_checked_before_calls(self):
        data = self.run_cli(*self.make, "--include-retries", "--freeze-only")
        self.assertEqual(data["planned"], 120 + 56)
        self.assertEqual(data["remaining"], data["planned"])
        self.assertEqual(data["status"], "frozen")
        with self.assertRaises(FileExistsError):
            self.run_cli(*self.make)
        (self.root / "review" / "reviews.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.run_cli("--resume")
        self.backend.assert_not_called()

    def test_malformed_review_is_covered_and_outage_is_never_retried(self):
        self.backend.side_effect = ProviderError("service down")
        with self.assertRaises(ProviderError):
            self.run_cli(*self.make, "--limit", "1")
        self.assertEqual(self.run_cli("--report")["remaining"], 85)

        def invalid(q, ms):
            if q.stage == "review":
                return Output("no", 1, 1, "stop")
            return infer(q, ms)

        self.backend.side_effect = invalid
        result = self.run_cli("--resume")
        self.assertEqual(result["ungraded"], 1)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["coverage"]["review"], {"malformed": 56})
        self.assertEqual(result["new_assignments"], 85)
        self.assertEqual(self.run_cli("--verify")["ungraded"], 1)
        self.assertEqual(self.backend.call_count, 1 + 58 + 56)

    def test_active_reservation_or_edited_manifest_prevents_new_calls(self):
        self.run_cli(*self.make, "--freeze-only")
        header = self.root / "work" / "trials" / "000000.jsonl"
        header.write_text('{"start":')
        self.assertEqual(self.run_cli("--report")["coverage"]["work"]["interrupted"], 1)
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.run_cli("--resume")
        (self.root / "benchmark.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "benchmark"):
            self.run_cli("--report")
        self.backend.assert_not_called()

    def test_invalid_combination_never_starts_collection(self):
        for flags in (
            ("--resume", "--include-retries"),
            ("--report", "--limit", "2"),
            ("--verify", "--seed", "7"),
            (*self.make, "--limit", "0"),
            (*self.make, "--freeze-only", "--limit", "1"),
        ):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.run_cli(*flags)
        self.assertFalse(self.root.exists())
        self.lookup.assert_not_called()
        self.backend.assert_not_called()
