import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iraa import chat, endpoint
from iraa.domain import encode
from iraa.protocol import Query
from iraa.transport import ProviderError


class EndpointTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "service.json"
        self.remote = {"name": "lab", "base_url": "https://service.example.com:8443/api/v1"}
        self.local = {"name": "example", "base_url": "http://127.0.0.1:8000/v1/"}
        self.key = "example-value-for-unit-testing"
        self.enterContext(patch.dict(os.environ, {"IRAA_LAB_API_KEY": self.key}))

    def profile(self, **kwargs):
        self.path.write_text(encode(self.local | kwargs))
        return chat.Profile.read(self.path)

    def test_address_and_no_secrets_in_profile(self):
        for address in (
            "http://example.com/v1",
            "http://localhost:8080",
            "http://127.0.0.1.example.net/v1",
            "https://user:pass@example.org/v1",
            "https://a.invalid/v1?key=123",
            "https://example.org/../chat",
            "http://127.0.0.1:0",
            "http://[::1]:99000/v1",
            "http://[::1]/v1#fragment",
            "file:///path",
        ):
            with self.subTest(address=address), self.assertRaises(ValueError):
                self.profile(base_url=address)
        self.assertTrue(self.profile(base_url="http://[::1]:4444/v1").service.local)
        for bad in (
            {"name": "LAB"},
            {"auth": 1},
            {"api_key": self.key},
            {"secret": self.key},
            {"models": ["ok", "ok@default"]},
            {"reported_models": {"alias": None}},
            {"models": ["record@on"]},
            {"models": [12]},
            {"models": ["alias", "canonical"], "reported_models": {"alias": "canonical"}},
            {"output": "markdown"},
            {"seeded": 1},
            {"token_field": "n"},
        ):
            with self.subTest(keys=tuple(bad)), self.assertRaises(ValueError) as exc:
                self.profile(**bad)
            self.assertNotIn(self.key, str(exc.exception))

    def test_trust_and_key_are_bound_to_host_before_connection(self):
        service = endpoint.Endpoint.parse(self.remote)
        for host in (None, "service.example.com", "example.com:8443"):
            with self.assertRaisesRegex(ValueError, "trust-host"):
                service.connect(host)
        with (
            patch.dict(os.environ, {"IRAA_LAB_API_KEY": "bad\nheader", "OPENAI_API_KEY": self.key}),
            self.assertRaisesRegex(ValueError, "IRAA_LAB_API_KEY"),
        ):
            service.connect("service.example.com:8443")
        with self.assertRaisesRegex(ValueError, "trust-host"):
            self.profile(auth=True).service.connect(None)
        client = service.connect("service.example.com:8443")
        self.assertNotIn(self.key, repr(client))
        self.assertNotIn("service.example", encode(service.public))
        with self.assertRaisesRegex(ValueError, "match"):
            chat.Adapter(client, self.profile().recipe)

    def test_redirects_errors_and_oversize_replies_never_reach_evidence(self):
        client = endpoint.Endpoint.parse(self.remote).connect("service.example.com:8443")
        with patch("iraa.endpoint.HTTPSConnection") as connect:
            connection = connect.return_value
            response = connection.getresponse.return_value
            for status, raw in (
                (301, b"redirect"),
                (401, self.key.encode()),
                (200, encode({"data": [{"id": self.key}]}).encode()),
                (200, b"not json"),
                (200, b'{"data":[],"data":[]}'),
                (200, b'{"data":[{"id":"a"},{"id":"a"}]}'),
                (200, b" " * (endpoint.MAX_REPLY + 1)),
            ):
                response.status = status
                response.read.return_value = raw
                previous = connect.call_count
                with self.subTest(status=status), self.assertRaises(ProviderError) as failed:
                    client.models()
                self.assertEqual(connect.call_count, previous + 1)
                self.assertNotIn(self.key, str(failed.exception))
            response.read.return_value = b'{"data":[{"id":"b"},{"id":"a"}]}'
            self.assertEqual(client.models(), ["a", "b"])
            method, path, body, headers = connection.request.call_args.args
            self.assertEqual((method, path, body), ("GET", "/api/v1/models", None))
            self.assertEqual(headers["Authorization"], f"Bearer {self.key}")
            self.assertEqual(connection.close.call_count, connect.call_count)
            connection.request.side_effect = TimeoutError(self.key)
            with self.assertRaises(TimeoutError) as timeout:
                client.models()
            self.assertNotIn(self.key, str(timeout.exception))

    def test_request_shapes_are_explicit_and_different_profiles_do_not_pool(self):
        identities = set()
        for mode in ("schema", "json", "prompt"):
            recipe = self.profile(output=mode, seeded=True, token_field="max_tokens").recipe
            model = recipe.resolve("a/model:1@low")
            identities.add(model.sha256)
            query = Query(model, "write", "instructions", {"facts": 2}, {"type": "object"}, 13, 45)
            body = chat.payload(recipe, query)
            self.assertEqual(body["messages"][1]["content"], '{"facts":2}')
            self.assertEqual((body["seed"], body["max_tokens"], body["reasoning_effort"]), (13, 45, "low"))
            self.assertNotIn("max_completion_tokens", body)
            if mode == "schema":
                self.assertEqual(body["response_format"]["json_schema"]["schema"], query.schema)
            elif mode == "json":
                self.assertEqual(body["response_format"], {"type": "json_object"})
            else:
                self.assertNotIn("response_format", body)
        self.assertEqual(len(identities), 3)

    def test_answer_requires_one_identified_choice_and_metered_tokens(self):
        choice = {"message": {"role": "assistant", "content": "text"}, "finish_reason": "stop"}
        usage = {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}
        envelope = {"model": "sample", "usage": usage, "choices": [choice]}
        self.assertEqual(chat.answer(envelope, "sample").text, "text")
        for bad in (
            {"model": "substitution"},
            {"choices": [choice, choice]},
            {"choices": [choice | {"finish_reason": "unknown"}]},
            {"usage": usage | {"completion_tokens": True}},
            {"usage": usage | {"total_tokens": 0}},
            {"usage": {}},
            {"choices": [choice | {"message": {"role": "assistant"}}]},
        ):
            with self.assertRaises(ProviderError):
                chat.answer(envelope | bad, "sample")
        for reason, detail in (
            ("stop", {"refusal": "declined"}),
            ("tool_calls", {"tool_calls": [{"id": "1"}]}),
            ("length", {"content": None}),
            ("content_filter", {}),
        ):
            row = {"message": choice["message"] | detail, "finish_reason": reason}
            output = chat.answer(envelope | {"choices": [row]}, "sample")
            self.assertEqual((output.text, output.finish), ("", reason))
