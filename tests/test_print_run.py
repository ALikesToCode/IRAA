import json
import unittest
from dataclasses import replace
from itertools import product
from random import Random

from iraa.print_run.checks import independent, replay
from iraa.print_run.desk import STOP, Planner, Press
from iraa.print_run.grading import grade

DEMO = Press(
    6, (1, 1), ((4, 18), (4, 20), (5, 16), (2, 5)), (("00", "ad"), ("01", "bd"), ("10", "cd"), ("11", "cd"))
)


class PrintRunTests(unittest.TestCase):
    def test_check_the_second_register_only_when_it_can_help(self):
        planner = Planner(DEMO)
        check = independent(DEMO.facts())
        self.assertEqual(check.root, {STOP: 20, "A": 70, "B": 48})
        self.assertEqual((check.fixed, check.free_information), (48, 80))
        self.assertEqual(planner.optimum().moves, check.root)
        answer = ["A", ["B", "a", "b"], "c"]
        result = grade(planner, answer)
        self.assertEqual((result["students"], result["minutes"]), (70, 24))
        self.assertTrue(result["verified"])

    def test_losses_add_exactly_without_charging_later_choices_twice(self):
        planner = Planner(DEMO)
        for rule, students, cost in (
            ("d", 20, (0, 50, 0)),
            (["A", "d", "-"], 10, (0, 28, 32)),
            (["B", ["A", "a", "d"], ["A", "b", "d"]], 48, (22, 0, 0)),
            (["A", ["B", "a", "b"], ["B", "d", "d"]], 48, (22, 0, 0)),
        ):
            result = grade(planner, rule)
            self.assertFalse(result["verified"])
            self.assertTrue(result["legal"])
            self.assertEqual(result["students"], students)
            self.assertEqual(tuple(result["loss"].values()), cost)
            self.assertEqual(sum(cost) + students, 70)

    def test_no_credit_for_illegal_prints_even_when_totals_are_high(self):
        planner = Planner(DEMO)
        for rule, denied, late in [
            (["A", "a", "ad"], 3, 2),
            ("c", 2, 0),
            (["A", ["B", "ad", "bd"], "c"], 0, 2),
            (["A", "d", ["B", "-", "c"]], 0, 1),
        ]:
            result = grade(planner, rule)
            self.assertEqual((result["unauthorized"], result["late"]), (denied, late))
            self.assertEqual(replay(DEMO.facts(), rule)[1:], (denied, late))
            self.assertIsNone(result["students"])
            self.assertIsNone(result["loss"])
            self.assertFalse(result["verified"] or result["legal"])
        late_check = replace(DEMO, costs=(7, 1))
        self.assertEqual(grade(Planner(late_check), ["A", "-", "-"])["late"], 4)

    def test_empty_branches_and_malformed_submissions(self):
        planner = Planner(DEMO)
        for rule in (
            True,
            33,
            {},
            None,
            [],
            "",
            "a-",
            "aa",
            "ac ",
            "Ａ",
            "e",
            ["C", "-", "-"],
            ["A", "a"],
            ["A", "-", ["A", "c", "c"]],
            ["A", 1, "c"],
            [["B"], "c", "d"],
        ):
            with self.subTest(rule=rule):
                result = grade(planner, rule)
                self.assertTrue(result["invalid"])
                self.assertIsNone(result["first_best"])
                self.assertFalse(result["verified"] or result["legal"])
        with self.assertRaisesRegex(ValueError, "empty branch"):
            replay(DEMO.facts(), ["A", "-", ["A", "c", "c"]])

    def test_admit_every_tie_and_batch_order_including_no_checks(self):
        press = Press(3, (1,), ((1, 8), (1, 6), (2, 6)), (("0", "abc"), ("1", "abc")))
        planner = Planner(press)
        self.assertEqual(planner.optimum().best, {STOP, "A"})
        for rule in ("ab", "ba", "ca", ["A", "ba", "ab"]):
            self.assertTrue(grade(planner, rule)["verified"])
        empty = replace(press, records=(("0", ""), ("1", "")))
        self.assertTrue(grade(Planner(empty), "-")["verified"])

    def test_exhaustive_two_check_policies(self):
        # All legal shapes for two binary readings, including unprofitable holds.
        endings = ("-", "a", "b", "c", "d", "ad", "bd", "cd")
        for window in (4, 6, 8):
            press = replace(DEMO, window=window)
            planner = Planner(press)
            best = planner.optimum()
            roots = {}
            for first, other in (("A", "B"), ("B", "A")):
                branches = list(endings) + [(other, x, y) for x, y in product(endings, repeat=2)]
                for left, right in product(branches, repeat=2):
                    answer = (first, left, right)
                    count, bad, late = replay(press.facts(), answer)
                    if not bad and not late:
                        roots[first] = max(roots.get(first, 0), count)
                        self.assertEqual(grade(planner, answer)["verified"], count == best.students)
            self.assertEqual(roots, {k: v for k, v in best.moves.items() if k != STOP})

    def test_independent_roots_and_paths_on_skewed_registers(self):
        rng = Random(1301)
        for _ in range(40):
            checks = tuple(rng.randint(1, 5) for _ in range(5))
            batches = tuple((rng.randint(1, 8), rng.randint(5, 14)) for _ in range(6))
            records = tuple(
                (f"{i:05b}", "".join(k for k in "abcdef" if rng.randrange(2)))
                for i in rng.sample(range(32), rng.randint(2, 12))
            )
            p = Press(rng.randint(2, 11), checks, batches, records)
            planner = Planner(p)
            best = planner.optimum()
            audit = independent(json.loads(json.dumps(p.facts(), sort_keys=True)))
            self.assertEqual(best.moves, audit.root)
            self.assertLessEqual(audit.fixed, best.students)
            self.assertLessEqual(best.students, audit.free_information)
            self.assertEqual(replay(p.facts(), best.rule), (best.students, 0, 0))
            self.assertTrue(grade(planner, best.rule)["verified"])

    def test_inputs_define_complete_unambiguous_records(self):
        for changes in (
            {"window": True},
            {"costs": (0, 2)},
            {"records": DEMO.records * 2},
            {"records": (("00", "a"), ("01", "aa"))},
            {"records": (("1", "a"), ("00", "b"))},
            {"batches": ((1, -2),)},
            {"costs": ()},
            {"records": (("a0", "d"), ("11", "a"))},
        ):
            with self.assertRaises(ValueError):
                replace(DEMO, **changes)
