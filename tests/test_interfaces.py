import io
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import benchmark, chat, interfaces
from iraa.domain import encode
from iraa.retrieval import study, vectors
from iraa.transport import Output, ProviderError
from tests.test_evidence import infer
from tests.test_trial import MODEL


class InterfacesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.left, self.right = self.root / "native", self.root / "compatible"
        self.enterContext(patch("socket.socket", side_effect=AssertionError("network")))
        self.settings = {"name": "loop", "base_url": "http://127.0.0.1:11434/v1", "models": ["local"]}
        self.profile = self.root / "profile.json"

    def text_plans(self, seed=21):
        model = replace(MODEL, backend="ollama/1")
        native = benchmark.freeze(self.left, (model,), (21,), False)
        self.profile.write_text(encode(self.settings | {"output": "schema", "seeded": True}))
        profile = chat.Profile.read(self.profile)
        other = benchmark.freeze(self.right, profile.select(None), (seed,), False, chat=profile.recipe)
        return native, other

    def test_matching_text_cases_can_disagree_without_changing_the_score(self):
        native, other = self.text_plans()

        def opposite(q, ms):
            return Output(
                {
                    "write": '{"writes":[]}',
                    "report": '{"status":"partial","reason":"none"}',
                    "review": '{"verdict":"reject","advice":"different"}',
                }[q.stage],
                10,
                10,
                "stop",
            )

        for p, responder in ((native, infer), (other, opposite)):
            benchmark.collect(p, responder, Mock(return_value=p.work.design.workers[0]), Mock())
        result = interfaces.text(self.left, self.right)
        common = result["comparison"]["common"]
        self.assertEqual(result["status"], "complete")
        self.assertEqual(common["native"]["pairs"], 14)
        self.assertEqual(common["both_fail"], 28)
        self.assertEqual(common["different_reports"], 28)
        self.assertEqual(common["different_effects"], 28)
        self.assertEqual(result["comparison"]["recovery"]["native"]["assigned"], 2)
        review = result["comparison"]["review"]
        self.assertEqual(review["different_verdicts"], 56)
        self.assertEqual(review["both_correct"], 0)
        self.assertEqual(review["native"]["false_accept"], 28)
        self.assertEqual(review["compatible"]["false_reject"], 28)
        self.assertNotIn("advice", encode(result))
        (self.left / "guide.html").write_text("changed")
        with self.assertRaisesRegex(ValueError, "benchmark output"):
            interfaces.text(self.left, self.right)

    def test_wrong_text_seeds_or_reversed_plan_order_are_rejected(self):
        self.text_plans(seed=22)
        with self.assertRaisesRegex(ValueError, "different text"):
            interfaces.text(self.left, self.right)
        with self.assertRaisesRegex(ValueError, "one native"):
            interfaces.text(self.right, self.left)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(interfaces.main(["text", str(self.left), str(self.right)]), 2)

    def embedding_plans(self):
        self.profile.write_text(encode(self.settings))
        p = vectors.Profile.read(self.profile)
        native = vectors.Encoder("local", "local", "ollama/1", "1" * 64)
        return study.freeze(self.left, (native,), (409,)), study.freeze(self.right, p.actors, (409,))

    def encoder(self, spec, change=False):
        def answer(actor, texts):
            target = spec.items[0].targets[0]
            docs = [[float(i == j) for j in range(8)] for i in range(8)]
            index = (target + int(change and texts == spec.items[0].inputs)) % 8
            return vectors.Batch(actor.name, 10, docs + [docs[index], docs[target]])

        return Mock(embed=answer)

    def test_compare_each_question_and_vector_batch_without_publishing_inputs(self):
        left, right = self.embedding_plans()
        study.run(left, self.encoder(left))
        study.run(right, self.encoder(right, True))
        result = interfaces.embeddings(self.left, self.right)
        summary = result["comparison"]
        self.assertEqual((summary["batches"], summary["identical_batches"]), (8, 7))
        self.assertEqual(summary["rank_changes"], 1)
        self.assertEqual(summary["native"]["scores"]["all"]["queries"], 16)
        self.assertNotIn(left.items[0].queries[0], encode(result))
        with self.assertRaisesRegex(ValueError, "matching encoder"):
            interfaces.embeddings(self.left, self.left)
        with self.assertRaisesRegex(ValueError, "changed"):
            interfaces._vectors(left, {"evidence_sha256": "0" * 64})
        (self.right / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "retrieval output"):
            interfaces.embeddings(self.left, self.right)

    def test_outage_withholds_embedding_comparison(self):
        left, right = self.embedding_plans()
        with self.assertRaises(ProviderError):
            study.run(left, Mock(embed=Mock(side_effect=TimeoutError)))
        study.run(left, self.encoder(left))
        study.run(right, self.encoder(right))
        result = interfaces.embeddings(self.left, self.right)
        self.assertIsNone(result["comparison"])
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["ungraded"], [1, 0])
