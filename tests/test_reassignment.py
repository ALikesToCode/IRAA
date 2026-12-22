from __future__ import annotations

import unittest
from itertools import product

from iraa.contingency import evaluate, greedy
from iraa.contingency_cases import CHANGES, ROLES
from iraa.reassignment import (
    COORDINATES,
    MIN_CHANGES,
    SEEDS,
    SIZE,
    Selection,
    audit,
    challenge,
    distance,
    find,
    problems,
)


def differences(day, other):
    fields = []
    for key in ("minutes", "now", "x", "y"):
        for a, b in zip(getattr(day, key), getattr(other, key), strict=True):
            if key == "minutes":
                fields.extend(["capacity"] if a != b else [])
            else:
                fields.extend(
                    name
                    for name, first, second in zip(
                        ("options", "duration", "value", "prerequisite"), a, b, strict=True
                    )
                    if first != second
                )
    return fields


class ReassignmentTests(unittest.TestCase):
    def test_every_pair_requires_several_simultaneous_morning_edits(self):
        distinct = set()
        for seed, role in product(SEEDS, ROLES):
            pairs = problems(seed, role)
            self.assertEqual(tuple(pairs), CHANGES)
            for kind, pair in pairs.items():
                good, bad, proposal, moves, gain = pair
                self.assertEqual(differences(good.day, bad.day), [kind])
                self.assertIn(proposal, good.best.plans)
                self.assertNotIn(proposal, bad.best.plans)
                for shift, solution in (good, bad):
                    self.assertNotIn(shift, distinct)
                    distinct.add(shift)
                    self.assertIn(len(solution.by_start), SIZE.starts)
                    self.assertNotIn(greedy(shift), solution.plans)
                    self.assertTrue(all(5 <= n <= 8 for n in shift.minutes))
                    for jobs in (shift.x, shift.y):
                        self.assertEqual(sum(bool(j.parent) for j in jobs), 5)
                        self.assertTrue(all(2 <= j.minutes <= 5 and 4 <= j.points <= 15 for j in jobs))
                    for plan in solution.plans:
                        self.assertEqual(evaluate(shift, plan).score, solution.objective)
                start = proposal.split("/")[0]
                current = bad.best.by_start[start]
                self.assertEqual(evaluate(bad.day, proposal).score, current)
                self.assertGreater(gain, 0)
                self.assertEqual(current[0] + gain, bad.best.objective[0])
                self.assertGreaterEqual(moves, MIN_CHANGES)
                close = [v for m, v in bad.best.by_start.items() if distance(start, m) < moves]
                self.assertEqual(max(close), current)
                self.assertTrue(
                    any(distance(start, m) == moves and v > current for m, v in bad.best.by_start.items())
                )
                self.assertTrue(
                    all(distance(a, b) >= MIN_CHANGES for a, b in product(good.best.starts, bad.best.starts))
                )
        self.assertEqual(len(distinct), 32)

    def test_first_match_and_independent_check(self):
        selected = find(9811, "worker", "duration")
        self.assertEqual(selected, COORDINATES[9811, "worker"][1])
        data = audit(challenge(9811, "worker", "duration", selected))
        self.assertEqual(data["minimum_changes"], 4)
        self.assertEqual(data["guarantee_gain"], 1)

    def test_reject_bad_coordinates_wrong_design_and_ordinary_shifts(self):
        with self.assertRaises(ValueError):
            problems(True, "worker")
        with self.assertRaises(ValueError):
            problems(9802, "reviewer")
        for bad in (Selection(-1, 0), Selection(0, 999), Selection(0, 0)):
            with self.assertRaises(ValueError):
                challenge(9811, "worker", "duration", bad)
        with self.assertRaises(ValueError):
            find(9811, "invalid", "value")
        with self.assertRaises(ValueError):
            find(9811, "worker", "unknown")
