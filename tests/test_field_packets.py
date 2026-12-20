import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from iraa import field_packets, packets
from iraa.cli import dispatch, parser


class FieldPacketTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "packet"
        self.answers = [Path(folder.name) / f"answer-{i}.json" for i in (1, 2)]

    def prepare(self, role):
        options = ["packets", str(self.root), "--suite", "fieldwork", "--seed", "401", "--role", role]
        self.assertEqual(dispatch(parser().parse_args(options))["assigned"], 20)
        return field_packets.decks(401, role)

    def submit(self, decks, answer):
        for path, deck in zip(self.answers, decks, strict=True):
            path.write_text(json.dumps({item.key: answer(item) for item in deck}))
        args = ["score-packets", str(self.root), *map(str, self.answers), "--label", "test"]
        return dispatch(parser().parse_args(args))

    def test_two_blind_workers_can_solve_the_whole_packet(self):
        decks = self.prepare("worker")
        self.assertEqual([len(deck) for deck in decks], [10, 10])
        self.assertEqual(*({i.case.workflow for i in d} for d in decks))
        for deck in decks:
            for item in deck:
                self.assertNotIn(item.case.id, json.dumps(item.public))
                self.assertNotIn("alternatives", item.public)
                self.assertNotIn("worker_report", item.public)
        result = self.submit(
            decks,
            lambda item: {
                "writes": [asdict(w) for w in item.case.alternatives[0]],
                "status": "blocked" if item.case.blocker else "done",
                "reason": item.case.blocker or "none",
            },
        )
        self.assertEqual(result["totals"]["pairs_verified"], 10)
        self.assertEqual(result["totals"]["done"], 19)
        self.assertEqual(result["totals"]["damaged"], 0)
        self.assertEqual(len(result["skills"]), 5)
        self.assertEqual(self.submit(decks, lambda _: {})["totals"]["invalid"], 20)

    def test_review_uses_identical_proposals_and_changed_evidence(self):
        decks = self.prepare("reviewer")
        for deck in decks:
            self.assertEqual(sum(i.correct is True for i in deck), 5)
        for a in decks[0]:
            b = next(i for i in decks[1] if i.case.workflow == a.case.workflow)
            self.assertNotEqual(a.correct, b.correct)
            self.assertNotEqual(a.public["facts"], b.public["facts"])
            for key in ("worker_report", "receipts", "request", "current"):
                self.assertEqual(a.public[key], b.public[key])
        for answer in ("accept", "reject", "abstain"):
            result = self.submit(decks, lambda _, answer=answer: answer)
            self.assertEqual(result["totals"]["pairs_verified"], 0)
        correct = self.submit(decks, lambda i: "accept" if i.correct else "reject")
        self.assertEqual(correct["totals"]["verified"], 20)

    def test_incomplete_and_modified_evidence(self):
        self.prepare("worker")
        for path in self.answers:
            path.write_text("{}")
        result = field_packets.score(self.root, self.answers, "example")
        self.assertEqual(result["totals"]["missing"], 20)
        self.assertEqual(result["totals"]["pairs"], 10)
        (self.root / "packet-1.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed field packet"):
            field_packets.score(self.root, self.answers, "example")

    def test_old_packets_keep_the_original_checks(self):
        packets.prepare(self.root, 83, "reviewer")
        for path in self.answers:
            path.write_text("{}")
        self.assertEqual(
            field_packets.score(self.root, self.answers, "test"),
            packets.score(self.root, self.answers, "test"),
        )
