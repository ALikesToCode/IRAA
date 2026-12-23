from __future__ import annotations

import unittest
from itertools import combinations, product

from iraa import gradebook_audit, gradebook_cases
from iraa.gradebook import BUILDS, Event, Log, replay, select, solve


def records(*rows: str) -> Log:
    return tuple(
        Event(chr(ord("A") + i), row[0], int(row[1]), int(row[2]), row[3]) for i, row in enumerate(rows)
    )


class GradebookTests(unittest.TestCase):
    def test_learner_and_attempt_scope_and_zero_as_a_real_mark(self):
        log = records("X139", "X210", "Y110", "Y212", "Z215", "Z22-")
        self.assertEqual(
            dict(zip(BUILDS, replay(log), strict=True)),
            {
                "correct": "02-",
                "zero": "92-",
                "arrival": "02-",
                "forget": "02-",
                "best": "92-",
                "shared": "90-",
                "equal": "02-",
            },
        )

    def test_equal_and_lower_revisions_and_reopening_a_withdrawal(self):
        # Withdrawing an unseen attempt still sets its revision.
        log = records("X12-", "X114", "Y225", "Y228", "Z136", "Z12-", "X217", "Z211", "Z22-", "Z230")
        self.assertEqual(replay(log), ("750", "756", "780", "750", "756", "-56", "780"))
        self.assertEqual(replay(log[:6]), ("-56", "-56", "48-", "456", "-56", "-56", "-86"))
        self.assertEqual(replay(records("X139", "X12-", "X117"))[3], "9--")
        reopened = replay(records("X13-", "X114", "X12-", "X120"))
        self.assertEqual(reopened[0], "---")
        self.assertEqual(reopened[3], "0--")

    def test_impossible_cases_and_key_validation(self):
        log = records("X111", "Y112")
        self.assertEqual(solve(log).shortest, ())
        self.assertIsNone(solve(log).detect)
        self.assertEqual(replay(()), ("---",) * 7)
        for bad in (log[::-1], log + log, (log[0]._replace(learner="A"),), (log[0]._replace(key="AB"),)):
            with self.assertRaises(ValueError):
                solve(bad)

    def test_every_subset_on_a_small_independent_fixture(self):
        log = records("X119", "X213", "X213", "X220", "Y137", "Y225", "Y222", "Y214", "Z12-", "Z116")
        self.assertEqual(replay(log), ("05-", "35-", "046", "056", "97-", "07-", "02-"))
        tests = []
        detect = None
        for n in range(1, len(log) + 1):
            for rows in combinations(log, n):
                answers = replay(rows)
                if answers.count(answers[0]) == 1 and detect is None:
                    detect = n
                if len(set(answers)) == 7:
                    tests.append("".join(r.key for r in rows))
            if tests:
                break
        self.assertTrue(tests)
        answer = solve(log)
        self.assertEqual(answer.shortest, tuple(tests))
        self.assertEqual(answer.detect, detect)

    def test_two_independent_methods_agree_on_every_tie_and_output(self):
        summary = gradebook_audit.audit()
        for size in gradebook_cases.LENGTHS:
            row = summary[str(size)]
            self.assertEqual(row["items"], 12)
            self.assertEqual(row["subsequences"], 12 * 2**size)
            self.assertGreater(max(row["ties"]), 1)
            self.assertTrue(all(d < n for d, n in zip(row["detect"], row["shortest"], strict=True)))
        for key in product(gradebook_cases.SEEDS, gradebook_cases.LENGTHS, gradebook_cases.EDITS):
            a, b = gradebook_cases.contrast(*key)
            for case, other in ((a, b), (b, a)):
                for test in case.solution.shortest:
                    self.assertLess(len(set(replay(select(other.log, test)))), 7)
                    self.assertTrue(all(len(set(test) ^ set(peer)) >= 4 for peer in other.solution.shortest))
