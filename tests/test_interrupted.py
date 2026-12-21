import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from iraa import benchmark, collection, evidence, review_study
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.transport import ProviderError
from tests.test_evidence import infer
from tests.test_trial import MODEL


class InterruptedTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "study"
        self.actor = replace(MODEL, backend="ollama/test")
        self.spec = benchmark.freeze(self.root, (self.actor,), (7,), False)
        self.work = self.spec.work.file(3)
        trial = self.spec.work.design.schedule()[3]
        self.work.write_text(encode({"start": evidence._header(self.spec.work, 3, trial)}) + "\n")
        self.review = self.spec.review.path(2)
        _, item = self.spec.review.slot(2)
        start = review_study._start(self.spec.review, 2, item.request(self.actor))
        self.review.write_text(encode({"start": start}) + "\n")
        self.provider = self.enterContext(patch("iraa.ollama.infer", side_effect=infer))
        self.resolve = self.enterContext(patch("iraa.ollama.resolve", return_value=self.actor))
        self.enterContext(patch("iraa.cli._progress"))
        self.keep = ["--keep-interrupted", self.cli("--report")["interruption_sha256"]]

    def cli(self, *flags):
        return dispatch(parser().parse_args(["benchmark", str(self.root), *flags]))

    def test_skip_only_identified_gaps_and_verify_partial_without_network(self):
        before = [p.read_bytes() for p in (self.work, self.review)]
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.cli("--resume")
        with self.assertRaisesRegex(ValueError, "untouched"):
            self.cli("--verify", *self.keep)
        self.provider.assert_not_called()
        paused = self.cli("--resume", *self.keep, "--limit", "32")
        self.assertEqual(paused["remaining"], 52)
        self.assertEqual(paused["status"], "paused")
        result = self.cli("--resume", *self.keep)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["ungraded"], 2)
        self.assertEqual([p.read_bytes() for p in (self.work, self.review)], before)
        self.assertEqual(self.provider.call_count, 29 * 2 + 55)
        self.assertFalse((self.root / "receipt.json").exists())
        self.provider.reset_mock()
        self.resolve.reset_mock()
        self.assertEqual(self.cli("--verify", *self.keep)["partial_sha256"], result["partial_sha256"])
        data = collection.snapshot(self.root.parent, ["study"], [])
        self.assertEqual(data["studies"]["counts"]["ungraded"], 2)
        self.provider.assert_not_called()
        self.resolve.assert_not_called()
        (self.root / "partial.html").write_text("stale")
        with self.assertRaisesRegex(ValueError, "partial export"):
            self.cli("--verify", *self.keep)

    def test_no_downgrade_to_ordinary_success_and_no_retry_on_corruption(self):
        self.cli("--resume", *self.keep)
        self.provider.reset_mock()
        self.spec.review.path(3).unlink()
        with self.assertRaisesRegex(ValueError, "missing assignments"):
            self.cli("--resume", *self.keep)
        self.provider.assert_not_called()

    def test_wrong_hash_new_gap_or_torn_header_refused_before_inference(self):
        for flags in [
            ("--verify", "--keep-interrupted", "x"),
            ("--resume", *self.keep, "--grant"),
            ("--report", *self.keep),
        ]:
            with self.assertRaises(ValueError):
                self.cli(*flags)
        self.review.write_bytes(self.review.read_bytes() + b"unfinished response")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.cli("--resume", *self.keep)
        self.work.write_bytes(b"")
        self.assertIn("recovery_error", self.cli("--report"))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.cli("--resume", *self.keep)
        self.provider.assert_not_called()

    def test_provider_error_keeps_reservation_before_remaining_reviews(self):
        self.cli("--resume", *self.keep, "--limit", "29")
        self.provider.side_effect = ProviderError("outage")
        with self.assertRaisesRegex(ProviderError, "review retained"):
            self.cli("--resume", *self.keep)
        self.provider.side_effect = infer
        self.assertEqual(self.cli("--resume", *self.keep)["ungraded"], 3)
        self.assertEqual(self.provider.call_count, 29 * 2 + 55)
