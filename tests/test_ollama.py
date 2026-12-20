import unittest
from unittest.mock import patch

from iraa.ollama import infer, resolve
from iraa.protocol import query
from iraa.transport import ProviderError
from tests.test_trial import MODEL


class OllamaTest(unittest.TestCase):
    def test_cloud_and_unpinned_models_never_reach_inference(self):
        base = {"name": "local", "digest": MODEL.sha256}
        with patch("iraa.ollama._request") as request:
            for spec in ("remote:cloud", "foo-cloud:tag"):
                with self.assertRaises(ProviderError):
                    resolve(spec)
            request.assert_not_called()
            for rows in ([], [base, base], [base | {"remote_host": "external"}]):
                request.side_effect = [{"version": "1"}, {"models": rows}]
                with self.assertRaises(ProviderError):
                    resolve("local")
            request.side_effect = [
                {"version": "1"},
                {"models": [base]},
                {"capabilities": ["completion"], "remote_model": "remote"},
            ]
            with self.assertRaises(ProviderError):
                resolve("local")

    def test_metadata_pin_and_visible_output_only(self):
        with patch("iraa.ollama._request") as request:
            request.side_effect = [
                {"version": "1"},
                {"models": [{"name": "local", "digest": MODEL.sha256}]},
                {"capabilities": ["completion"]},
                {
                    "model": "local",
                    "message": {"role": "assistant", "content": "{}", "thinking": "private"},
                    "eval_count": 4,
                    "prompt_eval_count": 24,
                    "done": True,
                    "done_reason": "stop",
                },
            ]
            model = resolve("local@off")
            self.assertEqual(model.sha256, MODEL.sha256)
            call = query(model, "write", {"block_reasons": []}, 12, 49)
            response = infer(call, 1300)
            path, timeout, payload = request.call_args.args
            self.assertEqual((path, timeout), ("/api/chat", 1300))
            self.assertIs(payload["think"], False)
            self.assertEqual(payload["options"]["num_predict"], 49)
            self.assertNotIn("private", repr(response))
            self.assertEqual(response.output_tokens, 4)

    def test_missing_metadata_is_not_zero_tokens(self):
        with patch("iraa.ollama._request") as request:
            for model in ("local", "wrong"):
                request.return_value = {
                    "model": model,
                    "message": {"role": "assistant", "content": "{}"},
                    "done": True,
                }
                with self.assertRaises(ProviderError):
                    infer(query(MODEL, "write", {"block_reasons": []}, 12, 49), 2000)
