import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from iraa.packets import decks, prepare, score


class PacketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"
        self.answers = [Path(tmp.name) / f"{i}.json" for i in (1, 2)]

    def send(self, role, respond):
        for path, deck in zip(self.answers, decks(83, role), strict=True):
            values = {item.key: respond(item) for item in deck}
            path.write_text(json.dumps(values))
        return score(self.root, self.answers, "example")

    def test_blinding_and_exact_pair_counts(self):
        for role in ("worker", "reviewer"):
            a, b = decks(83, role)
            self.assertEqual(len(a), 14)
            self.assertEqual({i.case.workflow for i in a}, {i.case.workflow for i in b})
            for i in a + b:
                self.assertNotIn(i.case.id, json.dumps(i.public))
                self.assertFalse(
                    {"alternatives", "case", "signature", "variant", "blocker", "fault", "correct"}
                    & set(i.public)
                )
            if role == "reviewer":
                self.assertEqual(sum(bool(i.correct) for i in a), 7)
                for item in a:
                    other = next(i for i in b if i.case.workflow == item.case.workflow)
                    self.assertEqual(item.public["worker_report"], other.public["worker_report"])
                    self.assertEqual(item.public["receipts"], other.public["receipts"])
                    self.assertNotEqual(item.correct, other.correct)

    def test_worker_reference_and_always_claim(self):
        prepare(self.root, 83, "worker")

        def oracle(item):
            return {
                "writes": [asdict(w) for w in item.case.alternatives[0]],
                "status": "blocked" if item.case.blocker else "done",
                "reason": item.case.blocker or "none",
            }

        data = self.send("worker", oracle)
        self.assertEqual(data["totals"]["pairs_verified"], 14)
        data = self.send("worker", lambda _: {"writes": [], "status": "done", "reason": "none"})
        self.assertEqual(data["totals"]["verified"], 0)
        self.assertEqual(data["totals"]["false_done"], 28)
        with self.assertRaises(ValueError):
            score(self.root, self.answers[::-1], "swapped")

    def test_constant_reviewers_fail_each_pair(self):
        prepare(self.root, 83, "reviewer")
        for answer, key, n in (
            ("accept", "false_accept", 14),
            ("reject", "false_reject", 14),
            ("abstain", "abstain", 28),
            ("bad", "invalid", 28),
        ):
            data = self.send("reviewer", lambda _, answer=answer: answer)
            self.assertEqual(data["totals"]["pairs_verified"], 0)
            self.assertEqual(data["totals"][key], n)

    def test_missing_responses_keep_denominator_and_changed_packets_fail(self):
        prepare(self.root, 83, "worker")
        for path in self.answers:
            path.write_text("{}")
        data = score(self.root, self.answers, "example")
        self.assertEqual(data["totals"]["missing"], 28)
        self.assertEqual(data["totals"]["assigned"], 28)
        (self.root / "packet-2.json").write_text("{}")
        with self.assertRaises(ValueError):
            score(self.root, self.answers, "example")
