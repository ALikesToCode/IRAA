"""Use development cases to check replay, controls, district counts and missing costs."""

from __future__ import annotations

import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from iraa.dispatch_evidence import MODEL
from iraa.switchboard.core import solutions
from iraa.switchboard.results import report
from iraa.switchboard.study import canonical, prepare, verify
from iraa.switchboard.trial import digits, instruction

PROVIDER = "local-example"
KEYS = (8, 5, 3, 1, 99)


def sample(p: Path, n: int, seal: str, answer: str) -> dict:
    time = f"2026-12-24T04:{n:02}:0"
    thread, run = f"desk{n}", f"run{n}"
    shared = {
        "sourceThreadId": thread,
        "runId": run,
        "visibility": "local",
        "status": "completed",
        "textTruncated": False,
    }
    event = dict(
        shared,
        type="command_execution",
        position=1,
        updatedAt=time + "2Z",
        text="$ cat " + str(p) + "\n" + p.read_text(),
    )
    reply = dict(
        shared,
        type="assistant_message",
        position=2,
        updatedAt=time + "3Z",
        createdBy="agent",
    )
    obs = {
        "request": MODEL,
        "observed": MODEL,
        "run_status": "completed",
        "attempt_status": "completed",
        "turn_status": "completed",
        "elapsed": 3,
        "aligned": 1,
        "usage": {"outputTokens": 5, "models": [MODEL], "hasSubagents": False},
    }
    digest = sha256(answer.encode()).hexdigest()
    return {
        "childThreadId": thread,
        "childRunId": run,
        "requested": time + "0Z",
        "start": time + "1Z",
        "stop": time + "4Z",
        "events": [event],
        "reply": reply,
        "observation": obs,
        "model": MODEL,
        "executedModel": MODEL,
        "providerInstanceId": PROVIDER,
        "options": [{"id": "effort", "value": "max"}],
        "status": "completed",
        "mode": "opusmax",
        "ordinal": n,
        "manifest_sha256": seal,
        "output_sha256": digest,
        "response_sha256": digest,
        "userCount": 1,
        "prompt": instruction(str(p)),
        "settingMatched": True,
        "briefMatched": True,
        "identity_confirmed": True,
        "reads": 1,
        "other_tools": 0,
        "access_matched": True,
        "matched": True,
        "timely": True,
    }


class ReplayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "study"
        self.folder = self.root / "opusmax"
        self.seal = prepare(self.root, KEYS)
        self.manifest, self.boards = verify(self.root, self.seal)

    def write(self, n):
        p = self.root / self.manifest["visits"][n - 1]["file"]
        free = next(solutions(self.boards[n - 1]), None)
        answer = "SWITCH EXTRA" if free is None else f"SWITCH {digits(free[0])} {digits(free[1])}"
        record = sample(p, n, self.seal, answer)
        (self.folder / f"receipt-{n}.json").write_bytes(canonical(record))
        for prefix in ("answer", "response"):
            (self.folder / f"{prefix}-{n}.txt").write_bytes(answer.encode())
        return record

    def read(self):
        return report(self.root, self.seal, PROVIDER)["opusmax"]

    def test_perfect_and_partial(self):
        self.assertIsNone(self.read()["all_started"]["output_tokens"]["sum"])
        for n in range(1, 8):
            self.write(n)
        partial = self.read()
        self.assertIsNone(partial["both_passed"])
        self.assertIsNone(partial["recurring_consequential_error"])
        self.assertEqual(partial["matched_replies"], 7)
        self.write(8)
        result = self.read()
        self.assertEqual(result["both_passed"], 4)
        self.assertIs(result["recurring_consequential_error"], False)
        self.assertEqual(result["all_started"]["elapsed_ms"]["sum"], 24000)
        data = json.dumps(result)
        for private in [
            PROVIDER,
            self.root.name,
            "SWITCH",
            "desk1",
            self.manifest["visits"][0]["file"],
        ]:
            self.assertNotIn(private, data)

    def test_wrong_order_and_corruption(self):
        r = self.write(2)
        with self.assertRaises(ValueError):
            self.read()
        self.write(1)
        path = self.folder / "receipt-2.json"
        for changes in (
            {"childThreadId": "desk1"},
            {"events": []},
            {"requested": "2026-12-24T04:01:01Z"},
            {"output_sha256": None},
            {"options": []},
            {"reads": True},
            {"prompt": "changed"},
            {"ordinal": 1},
        ):
            with self.subTest(fields=changes.keys()), self.assertRaises(ValueError):
                path.write_bytes(canonical({**r, **changes}))
                self.read()
        path.write_bytes(canonical(r))
        with self.assertRaises(ValueError):
            report(self.root, self.seal, "other")
        (self.folder / "answer-2.txt").write_text("SWITCH REVIEW")
        with self.assertRaises(ValueError):
            self.read()

    def test_unmatched_and_late_orders(self):
        for i in (1, 2):
            r = self.write(i)
            changes = (
                {"briefMatched": False, "prompt": "wrong", "matched": False}
                if i == 1
                else {
                    "timely": False,
                    "stop": "2026-12-24T10:00:00.001Z",
                    "matched": False,
                }
            )
            (self.folder / f"receipt-{i}.json").write_bytes(canonical({**r, **changes}))
        result = self.read()
        self.assertEqual(
            (
                result["late_replies"],
                result["other_unmatched_replies"],
                result["matched_replies"],
            ),
            (1, 1, 0),
        )
        self.assertEqual(result["among_matched_replies"]["pass"], 0)
        self.assertEqual(result["all_started"]["output_tokens"]["sum"], 10)
