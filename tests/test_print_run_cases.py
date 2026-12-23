import unittest
from dataclasses import replace
from random import Random

from iraa.print_run.cases import EDITS, SIZES, draw, pair, short_sighted
from iraa.print_run.checks import independent, replay
from iraa.print_run.desk import STOP, Planner
from iraa.print_run.grading import grade


class OrderTests(unittest.TestCase):
    def test_the_first_choice_changes_for_one_reason(self):
        for edit in EDITS:
            with self.subTest(edit=edit):
                result = pair(11713, "school", edit)
                original, altered = result.orders
                before = Planner(original).optimum()
                after = Planner(altered).optimum()
                self.assertTrue(1 <= result.draw <= 100)
                self.assertEqual(len(before.best), 1)
                self.assertEqual(len(after.best), 1)
                self.assertNotIn(STOP, before.best | after.best)
                self.assertFalse(before.best & after.best)
                self.assertGreater(before.students, after.students)
                for order, optimum in zip(result.orders, (before, after), strict=True):
                    self.assertEqual(independent(order.facts()).root, optimum.moves)
                    self.assertEqual(replay(order.facts(), optimum.rule), (optimum.students, 0, 0))
                if edit == "cost":
                    costs = list(original.costs)
                    costs[original.checks.index(next(iter(before.best)))] += 1
                    self.assertEqual(altered, replace(original, costs=tuple(costs)))
                elif edit == "deadline":
                    self.assertEqual(altered, replace(original, window=original.window - 1))
                else:
                    self.assertEqual(replace(original, records=altered.records), altered)
                    self.assertEqual(
                        [bits for bits, _ in original.records], [bits for bits, _ in altered.records]
                    )
                    removed = [
                        (a, b)
                        for (_, a), (_, b) in zip(original.records, altered.records, strict=True)
                        if a != b
                    ]
                    self.assertEqual(len(removed), 1)
                    a, b = removed[0]
                    self.assertLess(set(b), set(a))
                    self.assertEqual(len(set(a) - set(b)), 1)

    def test_reproduce_first_qualifying_draw(self):
        first = pair(11713, "school", "deadline")
        self.assertEqual(first.draw, 13)
        pair.cache_clear()
        self.assertEqual(pair(11713, "school", "deadline"), first)

    def test_rollout_is_legal_at_each_size_and_can_miss_the_optimum(self):
        for size, dimensions in SIZES.items():
            press = draw(Random(size), size)
            self.assertEqual(
                (len(press.checks), len(press.records), len(press.batches), press.window), dimensions
            )
            planner = Planner(press)
            for depth in (1, 2):
                rule = short_sighted(planner, depth)
                result = grade(planner, rule)
                self.assertTrue(result["legal"])
                self.assertEqual(replay(press.facts(), rule), (result["students"], 0, 0))
        original, altered = pair(11713, "school", "permission").orders
        actual = []
        for press in (original, altered):
            planner = Planner(press)
            actual.append([grade(planner, short_sighted(planner, k))["students"] for k in (1, 2)])
        self.assertEqual(actual, [[305, 345], [299, 339]])

    def test_reject_invalid_specification(self):
        for args in ((True, "school", "cost"), (3, "desk", "cost"), (3, "school", "points")):
            with self.assertRaises(ValueError):
                pair(*args)
        with self.assertRaises(ValueError):
            short_sighted(Planner(draw(Random(0), "school")), 3)
