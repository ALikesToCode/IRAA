"""Distinguish a shortcut in one generator from the actual mail merge scoring rules."""

import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace

from iraa.mail_merge.audit import replay
from iraa.mail_merge.cases import pair, response
from iraa.mail_merge.desk import Job, grade
from iraa.mail_merge.shortcut import audit, main, recover


class ShortcutTest(unittest.TestCase):
    def test_pruning_preserves_known_covers(self):
        for size in range(3):
            contrast = pair(14201 + size, size)
            for job, plan in zip(contrast.jobs, contrast.plans, strict=True):
                answer = recover(job)
                self.assertEqual(answer.survivors, job.slots)
                self.assertGreater(answer.initial, answer.survivors)
                self.assertGreater(answer.rounds, 0)
                self.assertEqual(set(answer.filters), set(plan))
                self.assertEqual(replay(job.document(), answer.filters), (0, 0, 0))

    def test_fewest_options_can_leave_excess_candidates(self):
        for job in pair(14220, 1).jobs:
            answer = recover(job)
            self.assertEqual(answer.survivors, 12)
            self.assertEqual(len(answer.filters), 8)
            self.assertTrue(grade(job, response(answer.filters))["verified"])

    def test_preview_is_irrelevant_and_signed_program_order_is_free(self):
        base, changed = pair(14201, 0).jobs
        self.assertEqual(recover(base), recover(replace(base, preview=(), addition="")))
        self.assertEqual(recover(changed), recover(replace(changed, addition=changed.addition[::-1])))
        self.assertEqual(replay(changed.document(), recover(base).filters), (len(changed.addition), 0, 0))
        self.assertEqual(replay(base.document(), recover(changed).filters), (0, len(changed.addition), 0))

    def test_general_register_can_have_a_valid_solution_the_shortcut_misses(self):
        job = Job(("ab", "a", "c"), "B", "b", False, 3, ())
        self.assertEqual(recover(job).filters, ())
        self.assertFalse(grade(job, response(recover(job).filters))["verified"])
        alternative = (("A", "ab"), ("B", "a"), ("C", "c"))
        self.assertTrue(grade(job, response(alternative))["verified"])

    def test_single_slot_is_respected_even_if_it_breaks_the_cover(self):
        job = replace(pair(14203, 2).jobs[1], slots=1)
        for enabled in (False, True):
            result = grade(job, response(recover(job, complements=enabled).filters))
            self.assertEqual(result["status"], "accepted")
            self.assertFalse(result["verified"])

    def test_score_uses_both_sides_and_reports_control_separately(self):
        with redirect_stdout(io.StringIO()) as out:
            main(["--start", "14201", "--start", "14202", "--start", "14203"])
        results = json.loads(out.getvalue())
        self.assertEqual([r["schools"] for r in results], [9, 11, 13])
        for row in results:
            self.assertEqual(row["pairs"], 1)
            self.assertEqual(row["unsigned"], 1)
            self.assertEqual(row["signed"], 1)
            self.assertEqual(row["without_complements"], 0)

    def test_require_distinct_draws(self):
        for starts, count in [
            ((1, 2), 1),
            ((1, 4, 1), 1),
            ((6, 1, 5), 2),
            ((1, 2, 3), 0),
            ((True, 2, 3), 1),
            ((1, 2, 3), True),
        ]:
            with self.subTest(starts=starts, count=count), self.assertRaises(ValueError):
                audit(starts, count)
