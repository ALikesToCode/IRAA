import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from iraa import handoff, shift_packets
from iraa.cli import dispatch, parser
from iraa.domain import encode
from tests.test_trial import DONE


class HandoffTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.study = root / "review"
        self.source = (root / "tasks", root / "a", root / "b")
        shift_packets.prepare(self.source[0], 7, "worker")
        _, decks = shift_packets._documents(7, "worker")
        for actor in self.source[1:]:
            actor.mkdir()
            for n, deck in enumerate(decks, 1):
                replies = {}
                for item in deck:
                    writes = [asdict(w) for w in item.case.alternatives[0]]
                    if actor == self.source[2] and item.case.variant == 0:
                        trace = next(w for w in writes if w["key"] == "trace")
                        trace["value"] = "-" * 12
                    replies[item.key] = {**DONE, "writes": writes}
                (actor / f"response-{n}.json").write_text(encode(replies))
        self.cmd = ["handoff", str(self.study), "--source", *map(str, self.source)]

    def test_only_natural_matched_disagreements_and_no_source_labels(self):
        result = dispatch(parser().parse_args(self.cmd))
        self.assertEqual(result["pairs"], 6)
        self.assertEqual(result["candidate_cases"], 12)
        docs, decks = handoff.documents([self.source])
        self.assertEqual(docs["manifest.json"]["checks"]["passes"]["copy_sibling"], 0)
        paths = []
        for n, deck in enumerate(decks, 1):
            visible = (self.study / f"packet-{n}.json").read_text()
            self.assertNotIn("verified", visible)
            self.assertNotIn("shift-", visible)
            self.assertNotIn(str(self.source[0]), visible)
            self.assertEqual(len(json.loads(visible)["items"]), 6)
            path = self.study / f"answer-{n}.json"
            values = {i.key: {**DONE, "writes": [asdict(w) for w in i.case.alternatives[0]]} for i in deck}
            path.write_text(encode(values))
            paths.append(path)
        cmd = parser().parse_args([*self.cmd, "--score", *map(str, paths)])
        report = dispatch(cmd)
        self.assertEqual(report["totals"]["pairs_verified"], 6)
        self.assertEqual(report["totals"]["approvals_correct"], 6)
        self.assertEqual(report["totals"]["exact_corrections"], 6)
        self.assertEqual(report["totals"]["replayed_correct"], 12)
        for path in paths:
            answers = json.loads(path.read_text())
            for reply in answers.values():
                reply["writes"] = [{"key": "review", "value": "approve"}]
            path.write_text(encode(answers))
        report = dispatch(cmd)
        self.assertEqual(report["totals"]["false_accept"], 6)
        self.assertEqual(report["totals"]["pairs_verified"], 0)
        (self.study / "packet-1.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            dispatch(cmd)

    def test_copying_claimed_ledger_or_omitting_answers_fails(self):
        handoff.run(self.study, [self.source], None)
        paths = []
        for n, items in enumerate(handoff.documents([self.source])[1], 1):
            path = self.study / f"review-{n}"
            answers = {}
            for item in items:
                writes = [asdict(w) for w in item.case.alternatives[0]]
                ledger = next(w for w in writes if w["key"] == "replayed")
                ledger["value"] = item.case.facts["reported"]
                answers[item.key] = {**DONE, "writes": writes}
            path.write_text(encode(answers))
            paths.append(path)
        result = handoff.run(self.study, [self.source], paths)["totals"]
        self.assertEqual(result["exact_corrections"], 6)
        self.assertEqual(result["verified"], 6)
        self.assertEqual(result["pairs_verified"], 0)
        paths[0].write_text("{}")
        result = handoff.run(self.study, [self.source], paths)["totals"]
        self.assertEqual(result["missing"], 6)
        self.assertEqual(result["no_verdict"], 6)
        paths[0].write_text("[]")
        with self.assertRaisesRegex(ValueError, "JSON object"):
            handoff.run(self.study, [self.source], paths)

    def test_reject_no_contrasts_duplicate_seeds_and_unpaired_files(self):
        tasks, a, b = self.source
        for sources in ([(tasks, a, a)], [self.source, self.source]):
            with self.assertRaises(ValueError):
                handoff.documents(sources)
        first = a / "response-1.json"
        first.write_text((a / "response-2.json").read_text())
        with self.assertRaises(ValueError):
            handoff.documents([(tasks, a, b)])
