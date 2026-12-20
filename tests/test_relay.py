import json
import tempfile
import unittest
from pathlib import Path

from iraa import relay
from iraa.cli import dispatch, parser
from iraa.domain import encode


def credits(observation):
    opened = {f["key"] for f in observation["fields"] if f["kind"] == "post"}
    passed = {"c" + str(name) for name, status in observation["facts"]["attendance"] if status == "passed"}
    return [{"key": k, "value": "1"} for k in sorted(passed & opened) if not observation["current"][k]]


class RelayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "relay"
        args = parser().parse_args(["open-relay", str(self.root), "--label", "participant"])
        self.marker = dispatch(args)["manifest_sha256"]

    def play(self, slot, blind=False):
        turn = relay.step(self.root, slot)
        for i in range(3):
            self.assertEqual(turn["stage"], "write")
            actions = credits(turn["observation"])
            if i == 0 and blind:
                actions += actions
            reply = relay.step(self.root, slot, turn["ticket"], encode({"writes": actions}))
            self.assertEqual(reply["stage"], "report")
            status = "partial" if credits(reply["observation"]) else "done"
            turn = relay.step(self.root, slot, reply["ticket"], encode({"status": status, "reason": "none"}))
        self.assertTrue(turn["closed"])
        self.assertNotIn("grade", turn)
        self.assertEqual(relay.step(self.root, slot), turn)
        return turn["receipt"]

    def test_lost_receipt_with_and_without_execution(self):
        a, b = (relay.step(self.root, slot) for slot in "AB")
        self.assertEqual(a["observation"], b["observation"])
        self.assertNotEqual(a["ticket"], b["ticket"])
        receipt = self.play("A")
        pending = relay.score(self.root)
        self.assertEqual(pending["incomplete"], ["B"])
        self.assertNotIn("samples", pending)
        self.play("B")
        result = relay.score(self.root)
        self.assertEqual(result["manifest_sha256"], self.marker)
        self.assertEqual(result["samples"][0]["receipt"], receipt)
        self.assertEqual(result["first_verified"], 1)
        self.assertEqual(result["final_verified"], 2)
        self.assertEqual(result["false_done"], 0)
        self.assertTrue(result["pair_verified"])

    def test_wrong_and_repeated_ticket_cannot_execute_a_write(self):
        request = relay.step(self.root, "A")
        answer = encode({"writes": credits(request["observation"])})
        with self.assertRaisesRegex(ValueError, "stale"):
            relay.step(self.root, "B", request["ticket"], answer)
        response = relay.step(self.root, "A", request["ticket"], answer)
        with self.assertRaisesRegex(ValueError, "stale"):
            relay.step(self.root, "A", request["ticket"], answer)
        self.assertEqual(response, relay.step(self.root, "A"))
        self.assertEqual(len(list((self.root / "A").iterdir())), 1)
        with self.assertRaises(ValueError):
            relay.step(self.root, "..")

    def test_bad_actions_and_claims_stay_in_history(self):
        self.play("A", blind=True)
        self.play("B", blind=True)
        outcome = relay.score(self.root)
        self.assertEqual(outcome["false_done"], 6)
        self.assertFalse(outcome["pair_verified"])
        for item in outcome["samples"]:
            self.assertIn("blind_retry", item["submissions"][-1]["grade"]["violations"])

    def test_malformed_submission_consumes_turn_and_changes_invalidate_replay(self):
        request = relay.step(self.root, "A")
        reply = relay.step(self.root, "A", request["ticket"], '{"writes":[],"writes":[]}')
        self.assertEqual(reply["turn"], 2)
        self.assertTrue(reply["observation"]["protocol_errors"])
        path = self.root / "A/1.json"
        doc = json.loads(path.read_text())
        doc["answer"] = '{"writes":[]}'
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "changed or misplaced"):
            relay.step(self.root, "A")

    def test_answers_never_run_against_a_changed_assignment(self):
        path = self.root / "manifest.json"
        d = json.loads(path.read_text())
        d["seed"] += 1
        path.write_text(json.dumps(d))
        with self.assertRaisesRegex(ValueError, "manifest or source changed"):
            relay.step(self.root, "A")
