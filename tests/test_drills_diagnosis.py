import json
import unittest
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from iraa.domain import digest, encode
from iraa.drills.cases import assignments
from iraa.drills.diagnosis import diagnose, replay
from iraa.drills.study import prepare, report
from iraa.drills.task import Checklist, mark
from iraa.priority.desk import District, trace

TUESDAY = District(4, ("A", "BC", "AC", "ACD", "BCD"), 3)


class Diagnosis(unittest.TestCase):
    def test_one_omitted_drill_changes_the_risk(self):
        row = replay(TUESDAY, Checklist(("bca", "ceb"), ("ABCD", "BDCA")))
        self.assertEqual((row["safe"], row["unsafe_approved"]), (1, 0))
        self.assertIsNone(row["fewest_misses"])
        self.assertIsNone(row["most_misses"])
        self.assertEqual(row["fewest_new_escapes_if_one_drill_skipped"], 3)
        self.assertEqual(row["most_new_escapes_if_one_drill_skipped"], 17)

    def test_distinguish_a_bad_proof_from_a_missed_repair(self):
        wrong = replay(TUESDAY, Checklist(("bca", "ceb"), ("ABCD", "BCAD")))
        self.assertEqual(wrong["unsafe_approved"], 0)
        self.assertEqual(wrong["overlapping_pairs"], 1)
        self.assertEqual(wrong["pairs_only_outside_checklist"], 1)
        stale = replay(TUESDAY, Checklist(("dca", "deb"), ("ACBD", "BDCA")))
        self.assertEqual(stale["unsafe_approved"], 3)
        self.assertEqual((stale["fewest_misses"], stale["most_misses"]), (2, 3))
        self.assertEqual(stale["misses_across_escapes"], 8)
        self.assertEqual(stale["fewest_new_escapes_if_one_drill_skipped"], 0)

    def test_all_three_school_registers(self):
        answer = Checklist(("abc", "bca"), ("ABC", "CBA"))
        letters = ("A", "B", "C", "AB", "AC", "BC", "ABC")
        mornings = ["".join(p) for p in permutations("abc")]
        lists = ["".join(p) for p in permutations("ABC")]
        for choices in product(letters, repeat=3):
            day = District(3, choices, 3)
            result = replay(day, answer)
            scored = mark(day, answer.raw())
            failures = [{m for m in mornings if "-" in trace(day, p, m)} for p in lists]
            misses = [len(f) for f in failures if f and f.isdisjoint(answer.drills)]
            sole = sorted(sum(f.intersection(answer.drills) == {m} for f in failures) for m in answer.drills)
            self.assertEqual(result["safe"], failures.count(set()))
            self.assertEqual(result["misses_across_escapes"], sum(misses))
            self.assertEqual(result["unsafe_approved"], scored["escapes"])
            self.assertEqual(result["overlapping_pairs"], scored["overlapping_pairs"])
            self.assertEqual(result["safe_witnesses"], scored["safe_witnesses"])
            self.assertEqual(result["fewest_new_escapes_if_one_drill_skipped"], sole[0])
            self.assertEqual(result["most_new_escapes_if_one_drill_skipped"], sole[1])

    def test_only_complete_settings_and_bound_answers(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "trial"
            seal = prepare(root, (4,), ("done", "partial"))["manifest_sha256"]
            task = assignments((4,))[0]
            (root / "partial/answer-1.json").write_bytes(task.solution.raw())
            first = root / "done/answer-1.json"
            first.write_bytes(task.solution.raw())
            (root / "done/answer-2.json").write_bytes(b"{}")
            results = report(root, seal)
            audit = diagnose(root, seal)
            self.assertEqual(audit["results_sha256"], digest(results))
            self.assertIsNone(audit["settings"]["partial"])
            good, bad = audit["settings"]["done"]
            self.assertEqual(good["safe"], task.safe)
            self.assertEqual(good["unsafe_approved"], 0)
            self.assertGreater(good["fewest_new_escapes_if_one_drill_skipped"], 0)
            self.assertIsNone(bad)
            for value in json.loads(task.solution.raw()).values():
                self.assertNotIn(encode(value), encode(audit))
            with patch("iraa.drills.diagnosis.report", return_value=results):
                first.write_bytes(task.solution.raw() + b" ")
                with self.assertRaisesRegex(ValueError, "changed"):
                    diagnose(root, seal)

    def test_refuse_unbounded_replay(self):
        with self.assertRaisesRegex(ValueError, "seven teachers"):
            replay(District(8, ("A",), 1), Checklist(("a",), ("ABCDEFGH",)))
