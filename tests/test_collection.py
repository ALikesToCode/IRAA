import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import benchmark, collection, evidence, plan, study, transfer
from iraa.retrieval import study as retrieval_study
from iraa.retrieval.vectors import Batch, Encoder
from iraa.transport import ProviderError
from tests.test_evidence import infer
from tests.test_transfer import resolve
from tests.test_trial import MODEL, OTHER


class CollectionTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.index = self.root / "archive.json"
        self.args = [str(self.index), "--root", str(self.root)]
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(redirect_stderr(io.StringIO()))

    def tiny(self, name):
        design = plan.Design((MODEL,), ("single",), split="development", workflows=("boundary",))
        return plan.freeze(self.root / name, design)

    def test_closed_work_review_and_controls_replay_without_access(self):
        paired = benchmark.freeze(self.root / "paired", (MODEL,), (7,), False)
        benchmark.collect(paired, infer, resolve, Mock())
        study.complete(self.tiny("check"), infer, resolve, Mock())
        with patch("iraa.grant._credential") as key, patch("iraa.ollama.infer") as call:
            args = [*self.args, "--record", "paired", "--checks", "check"]
            self.assertEqual(collection.main(args), 0)
            data = collection.check(self.root, self.index)
            self.assertEqual(data["studies"]["counts"]["graded"], 86)
            self.assertEqual(data["checks"]["counts"]["planned"], 2)
            self.assertNotIn("worker_report", self.index.read_text())
            self.assertEqual(collection.main(args), 2)
            self.assertEqual(collection.main(self.args), 0)
            key.assert_not_called()
            call.assert_not_called()
        (paired.review.root / "results.json").write_text("{}")
        self.assertEqual(collection.main(self.args), 2)

    def test_partial_coverage_stays_ungraded_and_bytes_pinned(self):
        spec = self.tiny("sample")
        with self.assertRaises(KeyboardInterrupt):
            evidence.run_pending(spec, Mock(side_effect=KeyboardInterrupt), resolve, Mock())
        report = spec.root / "results.json"
        report.write_text(json.dumps(study.analyze(spec, details=True)))
        self.assertEqual(collection.main([*self.args, "--record", "sample"]), 2)
        self.assertFalse(self.index.exists())
        evidence.run_pending(spec, infer, resolve, Mock())
        report.write_text(json.dumps(study.analyze(spec, details=True)))
        self.assertEqual(collection.main([*self.args, "--record", "sample"]), 0)
        data = collection.check(self.root, self.index)["studies"]
        self.assertEqual(data["counts"]["ungraded"], 1)
        self.assertEqual(data["counts"]["coverage"], {"finished": 1, "interrupted": 1})
        self.assertNotIn("receipt_sha256", data["runs"]["sample"])
        with spec.file(0).open("a") as stream:
            stream.write(" ")
        self.assertEqual(collection.main(self.args), 2)

    def test_sealed_provider_error_is_still_ungraded(self):
        spec = self.tiny("outage")
        with self.assertRaises(ProviderError):
            study.complete(spec, Mock(side_effect=ProviderError("unavailable")), resolve, Mock())
        study.complete(spec, infer, resolve, Mock())
        result = collection.snapshot(self.root, ["outage"], [])["studies"]
        self.assertIn("receipt_sha256", result["runs"]["outage"])
        self.assertEqual(result["counts"]["coverage"], {"finished": 1, "provider_error": 1})
        self.assertEqual((result["counts"]["graded"], result["counts"]["ungraded"]), (1, 1))

    def test_duplicated_missing_and_changed_studies_refused(self):
        spec = self.tiny("sample")
        study.complete(spec, infer, resolve, Mock())
        for names in (["sample", "sample"], ["../other"], ["absent"]):
            with self.assertRaises(ValueError):
                collection.snapshot(self.root, names, [])
        with self.assertRaises(ValueError):
            collection.snapshot(self.root, ["sample"], ["sample"])
        self.assertEqual(collection.main([*self.args, "--record", "sample"]), 0)
        data = json.loads(self.index.read_text())
        data["studies"]["counts"]["graded"] += 1
        self.index.write_text(json.dumps(data))
        self.assertEqual(collection.main(self.args), 2)
        (spec.root / "reviews.json").symlink_to("missing")
        with self.assertRaises(ValueError):
            collection.read(spec.root)

    def vectors(self):
        encoder = Encoder("small", "small", "ollama/1", "7" * 64)
        spec = retrieval_study.freeze(self.root / "vectors", (encoder,), (707,))
        provider = Mock()
        provider.embed.side_effect = TimeoutError
        with self.assertRaises(ProviderError):
            retrieval_study.run(spec, provider)
        provider.embed.side_effect = None
        provider.embed.return_value = Batch("small", 10, [[1, 2]] * 10)
        retrieval_study.run(spec, provider)
        return spec

    def test_embedding_batches_have_a_separate_unit_and_do_not_inflate_worker_counts(self):
        spec = self.vectors()
        study.complete(self.tiny("sample"), infer, resolve, Mock())
        with patch("socket.socket", side_effect=AssertionError("network")):
            self.assertEqual(collection.main([*self.args, "--record", "sample", "--retrieval", "vectors"]), 0)
            data = collection.check(self.root, self.index)
            self.assertEqual(data["format"], "iraa-collection/2")
            self.assertEqual(data["studies"]["counts"]["planned"], 2)
            self.assertEqual(data["retrieval"]["unit"], "pair_batch")
            self.assertEqual(data["retrieval"]["counts"]["planned"], 8)
            self.assertEqual(data["retrieval"]["counts"]["graded"], 7)
            self.assertEqual(data["retrieval"]["counts"]["coverage"], {"finished": 7, "timeout": 1})
            self.assertNotIn("embeddings", self.index.read_text())
            with self.assertRaisesRegex(ValueError, "separately"):
                collection.snapshot(self.root, ["vectors"], [])
            with self.assertRaisesRegex(ValueError, "embedding study"):
                collection.snapshot(self.root, [], [], ["sample"])
            with self.assertRaisesRegex(ValueError, "twice"):
                collection.snapshot(self.root, [], [], ["vectors", "vectors"])
            (spec.root / "receipt.json").write_text("{}")
            self.assertEqual(collection.main(self.args), 2)

    def test_retrieval_only_index_never_accepts_an_ambiguous_manifest(self):
        spec = self.vectors()
        self.assertEqual(collection.main([*self.args, "--retrieval", "vectors"]), 0)
        self.assertEqual(collection.main(self.args), 0)
        self.assertEqual(collection.check(self.root, self.index)["studies"]["counts"]["planned"], 0)
        (spec.root / "benchmark.json").symlink_to("missing")
        self.assertEqual(collection.main(self.args), 2)

    def test_transfer_requires_its_training_evidence(self):
        training = plan.freeze(self.root / "training", plan.Design((MODEL, OTHER), ("single",)))
        study.complete(training, infer, resolve, Mock())
        held = transfer.freeze(self.root / "held", training, (101,))
        study.complete(held, infer, resolve, Mock())
        with self.assertRaisesRegex(ValueError, "include the worker"):
            collection.snapshot(self.root, ["held"], [])
        count = collection.snapshot(self.root, ["held", "training"], [])["studies"]["counts"]
        self.assertEqual(count["graded"], 100)
