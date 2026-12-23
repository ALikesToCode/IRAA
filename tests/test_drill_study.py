import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.attempts import coverage
from iraa.drills.cases import assignments
from iraa.drills.study import prepare, report
from iraa.drills.task import mark


class Study(unittest.TestCase):
    def test_seed_and_packet_boundaries(self):
        for seeds in ((), (-1,), (True,), (1, 1)):
            with self.assertRaises(ValueError):
                assignments(seeds)
        first, second = assignments((4,))
        left, right = first.day.eligible, second.day.eligible
        self.assertEqual(sum(len(set(b) ^ set(a)) for a, b in zip(left, right, strict=True)), 1)
        self.assertEqual((len(first.solution.drills), len(second.solution.drills)), (11, 14))
        for task, other in ((first, second), (second, first)):
            self.assertLess(len(task.document()), 4096)
            self.assertLess(len(task.solution.drills), min(task.greedy, task.rare))
            self.assertGreater(mark(task.day, other.solution.raw())["escapes"], 0)

    def test_replay_missing_evidence_and_tampering(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "drills"
            first, second = assignments((4,))
            seal = prepare(root, (4,), ("sample",))["manifest_sha256"]
            ledger = {
                "format": "iraa-attempts/1",
                "manifest_sha256": seal,
                "settings": {"sample": [[], []]},
            }
            self.assertEqual(coverage(root, seal, ledger)["settings"]["sample"]["unobserved"], [1, 2])
            (root / "sample/answer-1.json").write_bytes(first.solution.raw())
            self.assertIsNone(report(root, seal)["settings"]["sample"]["totals"])
            path = root / "sample/answer-2.json"
            path.write_bytes(first.solution.raw())
            result = report(root, seal)["settings"]["sample"]
            self.assertEqual(result["procedure"], "unrecorded")
            self.assertEqual(result["totals"]["substantive"], 1)
            self.assertEqual(result["totals"]["pairs"], 0)
            path.write_bytes(second.solution.raw())
            self.assertEqual(report(root, seal)["settings"]["sample"]["totals"]["pairs"], 1)
            with self.assertRaisesRegex(ValueError, "digest"):
                report(root, "0" * 64)
            data = json.loads((root / first.name).read_bytes())
            (root / first.name).write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "assignment"):
                report(root, seal)
