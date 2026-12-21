import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iraa import benchmark, collection
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.transport import ProviderError


class ChatBenchmarkTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = folder / "bench"
        self.profile = folder / "service.json"
        self.host = "chat.example.org"
        self.config = {
            "name": "lab",
            "base_url": "https://" + self.host + "/v1",
            "models": ["test@low"],
            "reported_models": {"test": "test-1"},
        }
        self.write()
        self.args = ["--endpoint", str(self.profile)]
        self.live = [*self.args, "--trust-host", self.host, "--limit", "100"]
        self.key = "only-for-this-test"
        self.enterContext(patch.dict(os.environ, {"IRAA_LAB_API_KEY": self.key}))
        self.enterContext(patch("iraa.cli._progress"))
        self.request = self.enterContext(patch("iraa.endpoint.Client.request", side_effect=self.respond))
        self.ollama = self.enterContext(patch("iraa.ollama.infer"))
        self.grant = self.enterContext(patch("iraa.grant.preflight"))
        self.model = "test-1"

    def write(self, **changes):
        self.profile.write_text(encode(self.config | changes))

    def cli(self, *args):
        return dispatch(parser().parse_args(["benchmark", str(self.root), *args]))

    def respond(self, path, timeout, payload: dict | None = None):
        self.assertGreater(timeout, 0)
        if path == "/models":
            return {"data": [{"id": "test"}, {"id": "other"}]}
        self.assertEqual(path, "/chat/completions")
        assert payload is not None
        self.assertEqual(payload["model"], "test")
        self.assertNotIn("temperature", payload)
        self.assertIn("max_completion_tokens", payload)
        stage = payload["response_format"]["json_schema"]["name"]
        content = {
            "iraa_write": {"writes": []},
            "iraa_report": {"status": "partial", "reason": "none"},
            "iraa_review": {"verdict": "reject", "advice": "no"},
        }[stage]
        return {
            "model": self.model,
            "usage": {"prompt_tokens": 42, "completion_tokens": 19},
            "choices": [
                {
                    "message": {
                        "content": encode(content),
                        "role": "assistant",
                        "reasoning_content": "private thoughts",
                    },
                    "finish_reason": "stop",
                }
            ],
        }

    def freeze(self):
        return self.cli("--configured", *self.args, "--seed", "11", "--freeze-only")

    def test_list_freeze_collect_replay_keep_secret_and_reasoning_out_of_files(self):
        result = dispatch(parser().parse_args(["models", *self.args, "--trust-host", self.host]))
        self.assertEqual(result["listed"], ["other", "test"])
        self.assertEqual(result["configured"], ("test@low",))
        self.request.reset_mock()
        frozen = self.freeze()
        self.assertEqual(frozen["format"], "iraa-benchmark/4")
        self.assertEqual(frozen["planned"], 86)
        self.assertEqual(frozen["chat"]["location"], "hosted")
        self.request.assert_not_called()
        self.assertEqual(self.cli("--resume", *self.live)["status"], "complete")
        self.assertEqual(self.request.call_count, 30 * 2 + 56)
        self.ollama.assert_not_called()
        self.grant.assert_not_called()
        self.assertIn("Hosted model guide", (self.root / "guide.html").read_text())
        self.assertIsNone(json.loads((self.root / "work/results.json").read_text())["external_fee_usd"])
        for path in self.root.rglob("*"):
            if path.is_file():
                text = path.read_text()
                for private in (self.key, self.host, "private thoughts"):
                    self.assertNotIn(private, text)
        self.request.reset_mock()
        self.profile.unlink()
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.cli("--verify")["status"], "complete")
            self.assertEqual(self.cli("--report")["remaining"], 0)
            self.assertEqual(
                collection.snapshot(self.root.parent, ["bench"], [])["studies"]["counts"]["graded"], 86
            )
        self.request.assert_not_called()

    def test_no_network_on_host_drift_untrusted_or_unbounded_collection(self):
        self.freeze()
        for flags in (
            ["--resume", *self.args],
            ["--resume", *self.args, "--trust-host", self.host],
            ["--resume", *self.args, "--limit", "1"],
            ["--resume", *self.live, "--grant"],
            ["--resume"],
            ["--verify", *self.args],
            ["--configured", "--freeze-only"],
            ["--model", "other", *self.live],
            ["--all-local", *self.live],
        ):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.cli(*flags)
        for change in (
            {"output": "prompt"},
            {"seeded": True},
            {"base_url": "https://other.example.com/v1"},
            {"models": ["other"]},
            {"reported_models": {"test": "different"}},
        ):
            self.write(**change)
            with self.assertRaises(ValueError):
                self.cli("--resume", *self.live)
        self.request.assert_not_called()
        self.grant.assert_not_called()
        self.ollama.assert_not_called()

    def test_model_substitution_stays_ungraded_and_never_retries(self):
        self.write(base_url="http://127.0.0.1:8000/v1")
        self.model = "substitute"
        with self.assertRaisesRegex(ProviderError, "retained"):
            self.cli("--model", "test@low", *self.args, "--seed", "11")
        self.assertEqual(self.cli("--report")["coverage"]["work"]["provider_error"], 1)
        self.model = "test-1"
        self.assertEqual(self.cli("--resume", *self.args, "--limit", "2")["remaining"], 83)
        done = self.cli("--resume", *self.args)
        self.assertEqual((done["status"], done["ungraded"]), ("incomplete", 1))
        self.assertEqual(self.request.call_count, 1 + 29 * 2 + 56)
        self.assertIn("Loopback model guide", (self.root / "guide.html").read_text())
        self.assertEqual(self.cli("--verify")["ungraded"], 1)

    def test_profile_is_required_in_the_plan_and_bound_to_each_worker(self):
        self.freeze()
        path = self.root / "benchmark.json"
        manifest = json.loads(path.read_text())
        manifest["chat"]["seeded"] = True
        path.write_text(encode(manifest))
        with self.assertRaisesRegex(ValueError, "chat profile"):
            benchmark.load(self.root)
        del manifest["chat"]
        manifest["format"] = "iraa-benchmark/2"
        path.write_text(encode(manifest))
        with self.assertRaisesRegex(ValueError, "missing chat"):
            benchmark.load(self.root)
