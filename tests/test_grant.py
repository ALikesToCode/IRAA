import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from iraa import grant, grant_budget
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.grant_budget import CAP, CONTEXT, Budget
from iraa.protocol import Query, schema
from iraa.transport import Output, ProviderError
from tests.test_trial import MODEL

USAGE = {"input_tokens": 130, "output_tokens": 50, "total_tokens": 180}
NAME = "gpt-6-luna@low"


def response(**other):
    return 200, encode(
        {
            "object": "response",
            "model": grant.MODEL,
            "output": [
                {"type": "reasoning", "summary": ["never retain this"]},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": '{"writes":[]}'}],
                },
            ],
            "usage": USAGE,
            "status": "completed",
            **other,
        }
    ).encode()


def cli(*args):
    return dispatch(parser().parse_args(args))


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.budget = Budget(self.root)

    def test_create_only_and_no_automatic_reset(self):
        with self.assertRaises(FileNotFoundError):
            self.budget.reserve("a", "low")
        self.budget.initialize()
        self.assertEqual(self.budget.path.stat().st_mode & 0o777, 0o600)
        ticket = self.budget.reserve("a", "low")
        with self.assertRaises(FileExistsError):
            self.budget.initialize()
        self.assertEqual(Budget(self.root).status()["remaining"], CAP - CONTEXT)
        self.budget.settle(ticket, USAGE, 50)
        self.assertEqual(self.budget.status()["remaining"], CAP - 180)
        self.assertEqual(self.budget.status()["calls"], {"measured": 1})
        with self.assertRaises(ValueError):
            self.budget.settle(ticket, USAGE, 50)
        self.budget.path.chmod(0o640)
        with self.assertRaises(ValueError):
            self.budget.check_room()

    def test_pending_errors_and_invalid_usage_never_give_back_capacity(self):
        self.budget.initialize()
        ticket = self.budget.reserve("same", "high")
        held = self.budget.reserve("same", "high")
        self.budget.hold(held, "http_401")
        with self.assertRaises(ValueError):
            self.budget.settle(held, USAGE, 50)
        for changed in (
            {"total_tokens": 181},
            {"output_tokens": False},
            {"input_tokens": -1},
            {"input_tokens": None},
            {"input_tokens": CONTEXT, "total_tokens": CONTEXT + 50},
        ):
            with self.assertRaises(ValueError):
                self.budget.settle(ticket, USAGE | changed, 50)
        with self.assertRaises(ValueError):
            self.budget.settle(ticket, USAGE, 49)
        self.assertEqual(self.budget.status()["held"], 2 * CONTEXT)
        self.assertEqual(self.budget.status()["calls"], {"pending": 1, "http_401": 1})

    def test_atomic_reservations_when_only_one_context_fits(self):
        self.budget.initialize()

        def race(_):
            try:
                return Budget(self.root).reserve("pair", "medium")
            except ValueError:
                return None

        with patch.object(grant_budget, "CAP", CONTEXT + 179), ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(race, range(2)), [1, None])
            self.budget.settle(1, USAGE, 50)
            self.assertEqual(self.budget.status()["remaining"], CONTEXT - 1)
            with self.assertRaises(ValueError):
                self.budget.reserve("next", "medium")


class GrantTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(root))
        self.file = root / ".env"
        self.marker = "sk-" + "test-only" * 3
        self.file.write_text(f'export OPENAI_API_KEY="{self.marker}"\n')
        self.file.chmod(0o600)
        self.assertEqual(cli("grant-budget", "--init")["remaining"], 100_000_000)
        self.q = Query(grant.resolve(NAME), "write", "task", {"x": "y"}, schema("write", ()), 6, 200)

    def test_explicit_model_and_strict_schema(self):
        for spec in (grant.MODEL, NAME + "@high", "other@low", grant.MODEL + "@on"):
            with self.assertRaises(ValueError):
                grant.resolve(spec)
        with self.assertRaises(ValueError):
            grant.payload(replace(self.q, actor=MODEL))
        for effort in ("off", "low", "medium", "high", "xhigh"):
            packet = grant.payload(replace(self.q, actor=grant.resolve(f"{grant.MODEL}@{effort}")))
            self.assertEqual(packet["reasoning"]["effort"], "none" if effort == "off" else effort)
            self.assertEqual(packet["model"], grant.MODEL)
            self.assertFalse(packet["store"])
            self.assertEqual(packet["text"]["format"]["schema"], self.q.schema)
            self.assertTrue(packet["text"]["format"]["strict"])
            self.assertEqual(packet["max_output_tokens"], 200)
            self.assertNotIn("seed", packet)
            self.assertNotIn(self.marker, encode(packet))

    def test_tls_destination_usage_and_visible_content_only(self):
        with patch.object(grant, "HTTPSConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status, reply.read.return_value = response()
            output = grant.infer(self.q, 15000)
            self.assertEqual(output, Output('{"writes":[]}', 130, 50, "stop"))
            conn.assert_called_once_with("api.openai.com", timeout=15)
            sent = conn.return_value.request.call_args
            self.assertEqual(sent.args, ("POST", "/v1/responses"))
            self.assertEqual(json.loads(sent.kwargs["body"]), grant.payload(self.q))
            self.assertEqual(sent.kwargs["headers"]["Authorization"], b"Bearer " + self.marker.encode())
            self.assertEqual(cli("grant-budget")["measured"], 180)
            self.assertNotIn(self.marker.encode(), Budget(Path.cwd()).path.read_bytes())
            reply.status = 307
            with self.assertRaises(ProviderError):
                grant.infer(self.q, 15000)
            self.assertEqual(reply.read.call_count, 1)
            self.assertEqual(conn.return_value.request.call_count, 2)
            self.assertEqual(cli("grant-budget")["held"], CONTEXT)

    def test_incomplete_counts_and_refusal_are_grading_events(self):
        partial = response(status="incomplete", incomplete_details={"reason": "max_output_tokens"}, output=[])
        refused = response(
            output=[
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "refusal", "refusal": "private"}],
                }
            ]
        )
        with patch.object(grant, "_send", side_effect=[partial, refused]):
            self.assertEqual(grant.infer(self.q, 1000), Output("", 130, 50, "length"))
            self.assertEqual(grant.infer(self.q, 1000), Output("", 130, 50, "refusal"))
        self.assertEqual(cli("grant-budget")["measured"], 360)

    def test_unknown_usage_and_echoed_secrets_cannot_reach_records(self):
        for event in (
            (401, self.marker.encode()),
            OSError(self.marker),
            (200, self.marker.encode()),
            response(usage=None),
            (200, b'{"usage":{},"usage":{}}'),
        ):
            with patch.object(grant, "_send", side_effect=[event]) as send:
                with self.assertRaises(ProviderError) as error:
                    grant.infer(self.q, 1000)
                self.assertNotIn(self.marker, str(error.exception))
                send.assert_called_once()
        with patch.object(grant, "_send", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            grant.infer(self.q, 1000)
        self.assertEqual(cli("grant-budget")["held"], 6 * CONTEXT)
        with (
            patch.object(grant, "_send", return_value=response(model="unrequested")),
            self.assertRaises(ProviderError),
        ):
            grant.infer(self.q, 1000)
        self.assertEqual(cli("grant-budget")["measured"], 180)

    def test_bad_input_permissions_and_tiny_allowance_make_no_requests(self):
        with patch.object(grant, "_send") as send:
            with self.assertRaises(TimeoutError):
                grant.infer(replace(self.q, token_limit=15), 1000)
            with self.assertRaises(ProviderError):
                grant.infer(replace(self.q, system=self.marker), 1000)
            self.file.chmod(0o644)
            with self.assertRaises(ProviderError):
                grant.preflight()
            self.file.chmod(0o600)
            self.file.write_text(self.file.read_text() * 2)
            with self.assertRaises(ProviderError):
                grant.infer(self.q, 1000)
            self.file.rename("saved")
            self.file.symlink_to("saved")
            with self.assertRaises(ProviderError):
                grant.infer(self.q, 1000)
            send.assert_not_called()
        self.assertEqual(cli("grant-budget")["calls"], {})

    def test_frozen_plan_explicit_opt_in_and_offline_replay(self):
        with patch.object(grant, "_send", return_value=response()) as send, patch("iraa.cli._progress"):
            cli(
                "freeze",
                "sample",
                "--grant",
                "--model",
                NAME,
                "--mode",
                "single",
                "--workflow",
                "boundary",
                "--split",
                "development",
            )
            with patch("iraa.cli.ollama.resolve", return_value=MODEL), self.assertRaises(ValueError):
                cli("study", "sample", "--resume")
            send.assert_not_called()
            cli("study", "sample", "--grant", "--resume", "--limit", "1")
            self.assertEqual(send.call_count, 2)
            result = cli("study", "sample", "--grant", "--resume")
            self.assertEqual(send.call_count, 4)
            self.file.rename("saved")
            self.assertEqual(result["new_trials"], 1)
            self.assertEqual(cli("study", "sample", "--verify"), result | {"new_trials": 0})
            self.assertEqual(send.call_count, 4)
            for path in Path("sample").rglob("*"):
                if path.is_file():
                    self.assertNotIn(self.marker.encode(), path.read_bytes())
