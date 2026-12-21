import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iraa import benchmark, local_models
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.transport import ProviderError
from tests.test_evidence import infer


class LocalModelsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "study"
        self.tags = [
            {"name": "z:alias", "digest": "a" * 64},
            {"name": "image:remote", "digest": "1" * 64, "remote_host": "other"},
            {"name": "a:text", "digest": "a" * 64},
            {"name": "b:vectors", "digest": "b" * 64},
            {"name": "c:cloud", "digest": "c" * 64},
            {"name": "d:hidden", "digest": "d" * 64},
        ]
        self.unavailable = False
        self.reply: dict[str, dict] = {
            "a:text": {
                "capabilities": ["completion", "thinking"],
                "thinking": {"values": [False, True, "high"], "default": True},
            },
            "b:vectors": {"capabilities": ["embedding"]},
            "d:hidden": {"remote_model": "not-local"},
        }
        self.http = self.enterContext(patch("iraa.ollama._request", side_effect=self.api))
        self.enterContext(patch("iraa.cli._progress"))

    def api(self, path, timeout, data: dict | None = None):
        if path == "/api/version":
            return {"version": "1.2.0"}
        if path == "/api/tags":
            return {"models": self.tags}
        self.assertEqual(path, "/api/show")
        assert data is not None
        if self.unavailable:
            raise ProviderError("private provider error")
        return self.reply["a:text" if data["model"] == "z:alias" else data["model"]]

    def run_cli(self, *flags):
        return dispatch(parser().parse_args(["benchmark", str(self.root), *flags]))

    def test_models_excludes_remote_aliases_and_embeddings_without_generation(self):
        choices = dispatch(parser().parse_args(["models", "--all-efforts"]))
        self.assertEqual(choices["selected"], ["a:text@off", "a:text@on", "a:text@high"])
        self.assertEqual(
            [e["status"] for e in choices["entries"]],
            ["completion", "embedding", "remote", "remote", "remote", "alias"],
        )
        self.assertEqual(choices["entries"][-1]["alias_of"], "a:text")
        self.assertEqual(self.http.call_count, 5)
        self.assertEqual(local_models.discover().document()["selected"], ["a:text@on"])

    def test_server_default_only_when_levels_are_absent(self):
        self.reply["a:text"].pop("thinking")
        self.assertEqual(local_models.discover(True).document()["selected"], ["a:text@default"])
        self.reply["a:text"]["thinking"] = {"values": ["unrecognized"], "default": False}
        self.assertEqual(local_models.discover(True).entries[0].status, "unknown_efforts")
        self.unavailable = True
        data = local_models.discover().document()
        self.assertEqual(data["entries"][0]["status"], "unavailable")
        self.assertNotIn("private", encode(data))
        with self.assertRaisesRegex(ValueError, "no local"):
            self.run_cli("--all-local")
        self.assertFalse(self.root.exists())

    def test_reject_ambiguous_configuration_before_contact(self):
        with patch("iraa.grant.preflight") as grant:
            for flags in (
                ("--all-local", "--grant"),
                ("--model", "a:text", "--all-efforts"),
                ("--resume", "--all-efforts"),
            ):
                with self.assertRaisesRegex(ValueError, "all-local"):
                    self.run_cli(*flags)
            grant.assert_not_called()
            self.http.assert_not_called()
        self.tags.append(self.tags[2])
        with self.assertRaisesRegex(ProviderError, "repeated"):
            local_models.discover()

    def test_frozen_inventory_survives_new_installations_and_offline_replay(self):
        packet = self.run_cli("--all-local", "--seed", "17", "--freeze-only")
        self.assertEqual(packet["format"], "iraa-benchmark/3")
        self.assertEqual(packet["planned"], 86)
        self.tags.append({"name": "new:now", "digest": "e" * 64})
        with patch("iraa.ollama.infer", side_effect=infer) as provider:
            self.assertEqual(self.run_cli("--resume")["status"], "complete")
            self.assertEqual(provider.call_count, 116)
        self.http.reset_mock()
        self.assertEqual(self.run_cli("--verify")["inventory"], packet["inventory"])
        self.assertEqual(self.run_cli("--report")["remaining"], 0)
        self.http.assert_not_called()
        path = self.root / "benchmark.json"
        body = json.loads(path.read_text())
        body["inventory"]["entries"][0]["default"] = "off"
        path.write_text(encode(body))
        with self.assertRaisesRegex(ValueError, "inventory"):
            benchmark.load(self.root)

    def test_all_levels_have_the_same_task_count_and_pin_model_identity(self):
        report = self.run_cli("--all-local", "--all-efforts", "--seed", "17", "--freeze-only")
        self.assertEqual(report["planned"], 3 * 86)
        self.tags[2]["digest"] = "7" * 64
        with patch("iraa.ollama.infer") as provider:
            with self.assertRaisesRegex(ValueError, "model changed"):
                self.run_cli("--resume")
            provider.assert_not_called()
