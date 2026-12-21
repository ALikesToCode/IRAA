import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from iraa.cli import dispatch, main, parser
from iraa.domain import encode
from iraa.retrieval import study, vectors
from iraa.transport import ProviderError


class RetrievalStudyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "records"
        self.actor = vectors.Encoder("sample:1", "sample:1", "ollama/1", "3" * 64)
        self.installed = self.enterContext(
            patch("iraa.retrieval.vectors.installed", return_value=(self.actor,))
        )
        self.local = self.enterContext(patch("iraa.ollama._request", side_effect=self.answer))
        self.remote = self.enterContext(patch("iraa.endpoint.Client.request", side_effect=self.answer))
        self.width = 8

    def answer(self, route, timeout, data):
        self.assertEqual(timeout, 60_000)
        self.assertEqual(len(data["input"]), 10)
        rows = (
            [[float(i == j) for i in range(self.width)] for j in range(8)]
            if self.width >= 8
            else [[1.0] * self.width] * 8
        )
        rows += rows[:2]
        if route == "/api/embed":
            self.assertFalse(data["truncate"])
            return {"model": "sample:1", "prompt_eval_count": 25, "embeddings": rows}
        self.assertEqual((route, data["encoding_format"]), ("/embeddings", "float"))
        return {
            "model": "remote-1",
            "data": [{"embedding": rows[i], "index": i} for i in reversed(range(10))],
            "usage": {"prompt_tokens": 25},
        }

    def cli(self, *flags):
        return dispatch(parser().parse_args(["retrieval", str(self.root), *flags]))

    def test_freeze_pause_resume_and_replay_every_vector(self):
        receipt = self.cli("--all-local", "--seed", "130", "--freeze-only")
        self.assertEqual((receipt["planned"], receipt["remaining"]), (8, 8))
        self.local.assert_not_called()
        paused = self.cli("--resume", "--limit", "2")
        self.assertEqual(paused["remaining"], 6)
        self.assertIsNone(paused["models"][self.actor.name]["scores"])
        with self.assertRaisesRegex(ValueError, "missing"):
            self.cli("--verify")
        finished = self.cli("--resume")
        summary = finished["models"][self.actor.name]
        self.assertEqual(finished["status"], "complete")
        self.assertEqual((summary["measured_input_tokens"], summary["dimensions"]), (200, 8))
        self.assertEqual(self.local.call_count, 8)
        self.remote.assert_not_called()
        self.installed.reset_mock()
        self.assertEqual(self.cli("--verify"), finished)
        self.assertEqual(self.cli("--report")["models"], finished["models"])
        self.installed.assert_not_called()
        self.assertEqual(self.local.call_count, 8)
        path = study.load(self.root).path(2)
        raw = path.read_text()
        path.write_text(raw.replace('"tokens":25', '"tokens":26'))
        with self.assertRaisesRegex(ValueError, "changed retrieval evidence"):
            self.cli("--verify")
        path.write_text(raw)
        (self.root / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed retrieval output"):
            self.cli("--verify")
        with self.assertRaisesRegex(ValueError, "existing output differs"):
            self.cli("--resume")

    def test_compatible_profiles_verify_identity_and_unscramble_rows(self):
        path = self.root.parent / "api.json"
        profile = {
            "name": "test",
            "base_url": "https://api.example.org/v1",
            "models": ["remote"],
            "reported_models": {"remote": "remote-1"},
        }
        path.write_text(encode(profile))
        args = ["--endpoint", str(path)]
        with patch.dict(os.environ, {}, clear=True):
            self.cli("--configured", *args, "--seed", "15", "--freeze-only")
        self.remote.assert_not_called()
        with self.assertRaisesRegex(ValueError, "original"):
            self.cli("--resume")
        with self.assertRaisesRegex(ValueError, "limit"):
            self.cli("--resume", *args)
        with self.assertRaisesRegex(ValueError, "trust-host"):
            self.cli("--resume", *args, "--limit", "1")
        path.write_text(encode(profile | {"base_url": "https://other.example.org/v1"}))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.cli("--resume", *args, "--limit", "1")
        self.remote.assert_not_called()
        path.write_text(encode(profile))
        with patch.dict(os.environ, {"IRAA_TEST_API_KEY": "test-value"}):
            result = self.cli("--resume", *args, "--trust-host", "api.example.org", "--limit", "8")
        self.assertEqual(result["status"], "complete")
        evidence = study.load(self.root).path(1).read_text()
        row = json.loads(evidence.splitlines()[1])
        self.assertEqual(row["response"]["vectors"][0][0], 1)
        self.assertNotIn("test-value", evidence)
        self.assertEqual(self.remote.call_count, 8)
        self.local.assert_not_called()
        self.installed.assert_not_called()
        self.assertEqual(self.cli("--verify"), result)

    def test_model_drift_stops_before_any_reservation_and_bad_vectors_are_not_retried(self):
        self.cli("--model", self.actor.name, "--seed", "7", "--freeze-only")
        self.installed.return_value = (replace(self.actor, sha256="6" * 64),)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.cli("--resume")
        self.local.assert_not_called()
        self.assertFalse(any((self.root / "batches").iterdir()))
        self.installed.return_value = (self.actor,)
        self.cli("--resume", "--limit", "1")
        self.width = 3
        with self.assertRaisesRegex(ProviderError, "retained"):
            self.cli("--resume")
        self.width = 8
        result = self.cli("--resume")
        self.assertEqual(self.local.call_count, 8)
        self.assertEqual(result["coverage"], {"finished": 7, "provider_error": 1})
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["models"][self.actor.name]["scores"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["retrieval", str(self.root), "--verify"]), 1)
        self.assertEqual(self.local.call_count, 8)

    def test_source_and_task_pins_reject_drift_before_collection(self):
        self.cli("--all-local", "--seed", "30", "--freeze-only")
        path = self.root / study.FILE
        manifest = json.loads(path.read_text())["manifest"]
        self.assertTrue(
            {"study.py", "retrieval/study.py", "retrieval/records.py"} <= manifest["sources"].keys()
        )
        with (
            patch("iraa.retrieval.study.files._hash", return_value="0" * 64),
            self.assertRaisesRegex(ValueError, "source changed"),
        ):
            self.cli("--resume")
        data = json.loads(path.read_text())
        data["manifest"]["tasks"].reverse()
        path.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "tasks"):
            self.cli("--resume")
        self.local.assert_not_called()

    def test_model_groups_keep_denominators_when_one_service_fails(self):
        self.installed.return_value = (self.actor, replace(self.actor, name="other", reported="other"))
        self.cli("--all-local", "--seed", "42", "--freeze-only")
        with self.assertRaisesRegex(ProviderError, "retained"):
            self.cli("--resume")
        summary = self.cli("--report")
        self.assertEqual((summary["planned"], summary["remaining"], summary["ungraded"]), (16, 7, 8))
        self.assertEqual(summary["models"]["sample:1"]["scores"]["all"]["pairs"], 8)
        self.assertIsNone(summary["models"]["other"]["scores"])
        self.assertEqual(self.local.call_count, 9)

    def test_empty_reservation_symlink_or_extra_records_block_capture(self):
        self.cli("--all-local", "--seed", "21", "--freeze-only")
        spec = study.load(self.root)
        spec.path(1).touch()
        self.assertEqual(self.cli("--report")["coverage"]["interrupted"], 1)
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.cli("--resume")
        spec.path(2).symlink_to(spec.path(1))
        with self.assertRaisesRegex(ValueError, "link"):
            self.cli("--report")
        spec.path(1000).touch()
        with self.assertRaisesRegex(ValueError, "unexpected"):
            self.cli("--report")
        self.local.assert_not_called()

    def test_baseline_and_profile_arguments_cannot_spend(self):
        result = dispatch(parser().parse_args(["retrieval", "--baseline", "--seed", "7"]))
        self.assertEqual(result["bm25"]["all"]["pairs"], 8)
        for flags in (
            ["--baseline"],
            ["--all-local", "--limit", "0"],
            ["--configured"],
            ["--all-local", "--endpoint", "test"],
            ["--report", "--freeze-only"],
            ["--resume", "--seed", "7"],
            ["--verify", "--trust-host", "host"],
        ):
            with self.assertRaises(ValueError):
                self.cli(*flags)
        self.local.assert_not_called()
        self.remote.assert_not_called()
        self.installed.assert_not_called()

    def test_duplicate_indices_and_missing_usage_stay_ungraded(self):
        profile = self.root.parent / "api.json"
        profile.write_text(
            encode({"name": "test", "base_url": "http://127.0.0.1:8181/v1", "models": ["remote-1"]})
        )
        self.remote.side_effect = [
            {
                "model": "remote-1",
                "data": [{"embedding": [1], "index": 0}] * 10,
                "usage": {"prompt_tokens": 25},
            },
            {"model": "remote-1", "data": [{"embedding": [1], "index": i} for i in range(10)]},
            TimeoutError("unavailable"),
        ]
        self.cli("--configured", "--endpoint", str(profile), "--seed", "42", "--freeze-only")
        for _ in range(3):
            with self.assertRaisesRegex(ProviderError, "retained"):
                self.cli("--resume", "--endpoint", str(profile))
        self.assertEqual(self.cli("--report")["coverage"], {"provider_error": 2, "timeout": 1, "missing": 5})
        self.assertEqual(self.remote.call_count, 3)
